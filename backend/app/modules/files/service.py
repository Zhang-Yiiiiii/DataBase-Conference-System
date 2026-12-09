"""提供文件管理的业务操作。"""

from datetime import datetime, timezone
from io import BytesIO
import logging
from pathlib import Path
import secrets
from typing import BinaryIO, Literal

from PIL import Image, UnidentifiedImageError
from psycopg2.extensions import connection as DatabaseConnection

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.conferences.service import ConferenceService
from app.modules.files.repository import FileRepository
from app.modules.files.schemas import FileRecord, FileUploaded
from app.modules.files.storage import LocalFileStorage
from app.modules.files.documents import DocumentValidator, PaperFilePurpose, BODY_MAX_BYTES, ATTACHMENT_MAX_BYTES

IMAGE_MAX_BYTES = 2 * 1024 * 1024
logger = logging.getLogger(__name__)


class FileService:
    """处理文件管理的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        storage: 业务附件对应的本地文件存储。
        conferences: 供当前业务查询会议配置及管理身份的依赖。
        documents: 检查上传文件实际格式的校验器。
    """
    def __init__(self, database: Database, repository: FileRepository, storage: LocalFileStorage, conferences: ConferenceService) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
            storage: 业务附件对应的本地文件存储。
            conferences: 供当前业务查询会议配置及管理身份的依赖。
        """
        self.database = database
        self.repository = repository
        self.storage = storage
        self.conferences = conferences
        self.documents = DocumentValidator()

    def validate_image(self, name: str, content: bytes) -> str:
        """检查上传图片是否满足大小、格式和像素限制。

        图片限 2 MB，宽高均不得超过 4096 像素。

        Args:
            name: 原始文件名。
            content: 读取到的图片字节内容。

        Returns:
            规范化后的小写扩展名（png、jpg 或 jpeg）。

        Raises:
            BusinessError: 仅支持JPEG或PNG图片、图片不能为空，大小不能超过2MB、图片格式不匹配或尺寸超过4096×4096。
        """
        extension = Path(name).suffix.lower().lstrip('.')
        if extension not in {"png", "jpg", "jpeg"}:
            raise BusinessError("INVALID_IMAGE", "仅支持JPEG或PNG图片", 422)
        if not content or len(content) > IMAGE_MAX_BYTES:
            raise BusinessError("INVALID_FILE_SIZE", "图片不能为空，大小不能超过2MB", 422)
        try:
            # 先 verify 检查文件头与结构完整性，再重新打开 load 完成全像素解码防畸形图
            with Image.open(BytesIO(content)) as picture:
                expected = "PNG" if extension == "png" else "JPEG"
                if picture.format != expected or not (0 < picture.width <= 4096 and 0 < picture.height <= 4096):
                    raise BusinessError("INVALID_IMAGE", "图片格式不匹配或尺寸超过4096×4096", 422)
                picture.verify()
            with Image.open(BytesIO(content)) as picture:
                picture.load()
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
            raise BusinessError("INVALID_IMAGE", "图片无法读取，请选择有效的JPEG或PNG文件", 422) from None
        return extension

    def upload_logo(self, conference_id: int, user_id: int, filename: str | None, source: BinaryIO) -> FileUploaded:
        """会议管理员上传供组织单位展示使用的标志图片。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            filename: 用户上传时提供的原始文件名。
            source: 文件上传的数据流。

        Returns:
            已上传文件的编号、原始文件名、实际格式及大小。
        """
        return self.upload_image(user_id, filename, source, conference_id)

    def upload_image(self, user_id: int, filename: str | None, source: BinaryIO, conference_id: int | None = None) -> FileUploaded:
        """保存用户上传的专家照片或会议组织单位标志。

        conference_id 有值时，仅该会议管理员可上传。

        Args:
            user_id: 目标用户账号的编号。
            filename: 用户上传时提供的原始文件名。
            source: 文件上传的数据流。
            conference_id: 目标会议的编号。

        Returns:
            已上传文件的编号、名称、实际格式及大小。
        """
        return self.store_upload(user_id, filename, source, 'image', conference_id)

    def store_upload(self, user_id: int, filename: str | None, source: BinaryIO,
                     kind: Literal['image', 'body', 'attachment', 'slides', 'announcement', 'resource'], conference_id: int | None = None) -> FileUploaded:
        """校验并落盘保存上传文件，写入元数据记录（未关联前仅上传者可读）。

        若数据库写入或提交失败，会自动补偿删除本次已写入磁盘的文件。

        Args:
            user_id: 当前登录上传者用户编号。
            filename: 上传请求中的原始文件名（会自动剥离路径前缀）。
            source: 文件二进制内容流，最多读取“大小上限 + 1 字节”以防内存溢出。
            kind: 文件业务类别，决定允许的格式与大小上限。
            conference_id: 可选；传入时校验当前用户具备该会议管理权限。

        Returns:
            保存成功的文件元数据（含新生成的文件编号）。

        Raises:
            BusinessError: 文件名称为空、过长或包含非法字符。
        """
        name = (filename or '').replace('\\', '/').rsplit('/', 1)[-1].strip()
        if not name or len(name.encode('utf-8')) > 255 or any(ord(character) < 32 for character in name):
            raise BusinessError("INVALID_FILENAME", "文件名称为空、过长或包含非法字符", 422)
        key: str | None = None
        written = False
        try:
            with self.database.transaction() as connection:
                if conference_id is not None:
                    self.conferences.require_admin(connection, conference_id, user_id)
                limit = IMAGE_MAX_BYTES if kind == 'image' else BODY_MAX_BYTES if kind == 'body' else ATTACHMENT_MAX_BYTES
                content = source.read(limit + 1)
                file_type = self.validate_image(name, content) if kind == 'image' else self.documents.validate(name, content, kind)
                # 生成随机十六进制存储键，避免暴露原文件名或发生路径穿越
                key = secrets.token_hex(16) + '.' + file_type
                self.storage.write(key, content)
                written = True
                file_id = self.repository.create(connection, name, key, file_type, len(content), user_id)
            return FileUploaded(id=str(file_id), original_name=name, file_type=file_type, size_bytes=len(content))
        except Exception:
            # 事务回滚补偿：清理已落盘的孤儿文件
            if written and key is not None:
                try:
                    self.storage.remove(key)
                except OSError:
                    logger.error("上传失败后未能清理文件：%s", key)
            raise

    def prepare_logo_link(
        self, connection: DatabaseConnection, file_id: int, user_id: int, organization_id: int | None, previous_id: int | None,
    ) -> None:
        """校验待关联的单位标志或专家照片是否可用。

        图片须归上传者所有，且不得被其他业务记录占用。保留原图片时沿用当前关联。

        Args:
            connection: 与外层业务保存共用的事务连接。
            file_id: 待关联的文件编号。
            user_id: 当前操作用户编号。
            organization_id: 编辑单位时传入当前单位编号以排除自身占用；新建或照片传 None。
            previous_id: 原关联文件编号；保持原图时允许同会议其他管理员保存。

        Raises:
            BusinessError: 文件不存在、只能关联自己上传的文件、该文件已用于其他资料，请重新上传。
        """
        record = self.repository.find(connection, file_id, for_update=True)
        if record is None:
            raise BusinessError("FILE_NOT_FOUND", "文件不存在", 404)
        if previous_id != file_id and record.uploaded_by != user_id:
            raise BusinessError("FILE_FORBIDDEN", "只能关联自己上传的文件", 403)
        if self.repository.has_references(connection, file_id, organization_id or 0):
            raise BusinessError("FILE_IN_USE", "该文件已用于其他资料，请重新上传", 409)
        try:
            with self.storage.path(record.storage_key).open('rb') as stream:
                content = stream.read(IMAGE_MAX_BYTES + 1)
        except (OSError, ValueError):
            raise BusinessError("FILE_NOT_FOUND", "图片文件不可用，请重新上传", 404) from None
        self.validate_image(record.original_name, content)
        # 取消未关联文件的延迟清理计划
        self.repository.keep(connection, file_id)

    def prepare_photo_link(self, connection: DatabaseConnection, file_id: int, user_id: int) -> None:
        """为个人资料关联新照片，检查上传者及文件占用，并取消清理时间。

        connection 与资料更新共用事务；当前照片未变时由调用方跳过此方法。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。
            user_id: 目标用户账号的编号。
        """
        # 新照片与新Logo使用相同的所有权、引用和图片内容检查
        self.prepare_logo_link(connection, file_id, user_id, None, None)

    def get_content(self, file_id: int, user_id: int | None) -> tuple[FileRecord, Path]:
        """按文件真实业务关联动态鉴权，返回文件记录与服务端磁盘路径。

        已关联文件严格按对应业务角色鉴权（不以上传者身份兜底）；仅未关联暂存文件允许上传者读取。

        Args:
            file_id: 请求下载或预览的文件编号。
            user_id: 当前登录用户编号；未登录访客传 None。

        Returns:
            二元组 (record, path)： - record: 文件元数据（仅具备审稿人权限时会自动替换为匿名文件名）。 - path: 经
            校验存在的本地磁盘文件路径。

        Raises:
            BusinessError: 文件不存在、无权访问此文件、文件内容不存在。
        """
        with self.database.transaction() as connection:
            record = self.repository.find(connection, file_id)
            if record is None:
                raise BusinessError("FILE_NOT_FOUND", "文件不存在", 404)
            # 依次按 Logo、头像、原稿、定稿、报告幻灯片、门户公告/资料检查业务读权限
            allowed = self.repository.can_read_logo(connection, file_id, user_id)
            if not allowed:
                allowed = self.repository.can_read_photo(connection, file_id, user_id)
            if not allowed:
                allowed = self.repository.can_read_paper_file(connection, file_id, user_id)
            if not allowed:
                allowed = self.repository.can_read_final_file(connection, file_id, user_id)
            if not allowed:
                allowed = self.repository.can_read_talk_file(connection, file_id, user_id)
            if not allowed:
                allowed = self.repository.can_read_portal_file(connection, file_id, user_id)
            # 仅当文件尚未被任何业务表引用时，允许原上传者预览自己的暂存文件
            if not allowed and not self.repository.has_references(connection, file_id):
                allowed = user_id == record.uploaded_by
            if not allowed or record.file_type not in {"png", "jpg", "jpeg", "pdf", "doc", "docx", "zip", "ppt", "pptx"}:
                raise BusinessError("FILE_FORBIDDEN", "无权访问此文件", 403)
            # 若当前用户仅通过审稿任务获得访问权，强制抹除原文件名以保护双盲匿名性
            if self.repository.needs_anonymous_name(connection, file_id, user_id):
                record = record.model_copy(update={'original_name': f'review-file-{file_id}.{record.file_type}'})
        try:
            path = self.storage.path(record.storage_key)
            if not path.is_file():
                raise BusinessError("FILE_NOT_FOUND", "文件内容不存在", 404)
        except ValueError:
            raise BusinessError("FILE_NOT_FOUND", "文件内容不可用", 404) from None
        return record, path

    def prepare_paper_files(self, connection: DatabaseConnection, user_id: int,
                            body_file_id: str | None, attachment_ids: list[str],
                            paper_id: int = 0, previous_ids: set[int] | None = None, final_id: int = 0) -> None:
        """校验原稿或定稿选用的正文与补充材料。

        paper_id 用于排除当前原稿的文件引用，final_id 用于排除当前定稿的引用，两者默认值均为 0。新增文件须属于提交者并符合相应用途，
        移除的文件安排延迟清理。

        Args:
            connection: 与外层论文/定稿保存共用的事务连接。
            user_id: 当前提交人用户编号。
            body_file_id: 新表单的正文文件编号，可为 None。
            attachment_ids: 新表单的补充材料文件编号列表。
            paper_id: 编辑原稿时传入论文编号以排除自身引用；新登记传 0。
            previous_ids: 本次保存前已关联的文件编号集合。
            final_id: 重新提交定稿时传入定稿论文编号（不排除原送审稿文件占用）。

        Raises:
            BusinessError: 文件缺失、上传归属不符、已被其他业务占用或文件内容不符合用途。
        """
        previous = previous_ids or set()
        proposed = {int(value) for value in attachment_ids}
        if body_file_id is not None:
            proposed.add(int(body_file_id))
        # 按文件编号升序加锁，防止并发保存多文件时发生死锁
        for file_id in sorted(proposed | previous):
            record = self.repository.find(connection, file_id, for_update=True)
            if record is None:
                raise BusinessError('FILE_NOT_FOUND', '引用的文件不存在，请重新上传', 404)
            # 被替换或移除的旧文件标记延迟清理，不立即删盘以防事务回滚丢失数据
            if file_id not in proposed:
                self.repository.schedule_cleanup(connection, file_id)
                continue
            if file_id not in previous and record.uploaded_by != user_id:
                raise BusinessError('FILE_FORBIDDEN', '只能关联自己上传的文件', 403)
            if self.repository.has_references(connection, file_id, exclude_paper_id=paper_id, exclude_final_id=final_id):
                raise BusinessError('FILE_IN_USE', '文件已用于其他资料，请重新上传', 409)
            purpose: PaperFilePurpose = 'body' if str(file_id) == body_file_id else 'attachment'
            limit = BODY_MAX_BYTES if purpose == 'body' else ATTACHMENT_MAX_BYTES
            try:
                with self.storage.path(record.storage_key).open('rb') as stream:
                    content = stream.read(limit + 1)
            except (OSError, ValueError):
                raise BusinessError('FILE_NOT_FOUND', '文件内容不存在，请重新上传', 404) from None
            self.documents.validate(record.original_name, content, purpose)
            self.repository.keep(connection, file_id)

    def cleanup_unused(self, limit: int = 100) -> int:
        """批量清理已到期且无业务引用的孤儿文件，返回实际删除数量。

        每个候选文件在独立事务中锁定并复查引用，已被重新关联的取消清理，删盘失败则记录重试时间。

        Args:
            limit: 单次最多扫描处理的候选文件数量（1～1000）。

        Returns:
            本次成功删除磁盘文件与数据库记录的总数。

        Raises:
            ValueError: 单次清理数量须为1～1000。
        """
        if not 1 <= limit <= 1000:
            raise ValueError("单次清理数量须为1～1000")
        with self.database.transaction() as connection:
            candidates = self.repository.expired_ids(connection, limit)
        removed = 0
        for file_id in candidates:
            with self.database.transaction() as connection:
                record = self.repository.find(connection, file_id, for_update=True)
                # 锁定后复查清理时间，防止并发关联刚刚取消了清理计划
                if record is None or record.cleanup_after is None or record.cleanup_after > datetime.now(timezone.utc):
                    continue
                if self.repository.has_references(connection, file_id):
                    self.repository.keep(connection, file_id)
                    continue
                # 先删磁盘文件再删数据库记录，避免删库成功但磁盘残留无法追踪
                try:
                    self.storage.remove(record.storage_key)
                except (OSError, ValueError):
                    self.repository.record_cleanup_error(connection, file_id)
                    continue
                self.repository.delete(connection, file_id)
                removed += 1
        return removed
