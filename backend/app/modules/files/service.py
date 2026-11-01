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
    def __init__(self, database: Database, repository: FileRepository, storage: LocalFileStorage, conferences: ConferenceService) -> None:
        self.database = database
        self.repository = repository
        self.storage = storage
        self.conferences = conferences
        self.documents = DocumentValidator()

    def validate_image(self, name: str, content: bytes) -> str:
        """检查文件扩展名、实际格式、大小和图片解码，返回规范化扩展名。

        name是原文件名，content是读取到的字节。照片和Logo限JPEG/PNG、2MB、4096×4096。
        """
        extension = Path(name).suffix.lower().lstrip('.')
        if extension not in {"png", "jpg", "jpeg"}:
            raise BusinessError("INVALID_IMAGE", "仅支持JPEG或PNG图片", 422)
        if not content or len(content) > IMAGE_MAX_BYTES:
            raise BusinessError("INVALID_FILE_SIZE", "图片不能为空，大小不能超过2MB", 422)
        try:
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
        """上传会议Logo，conference_id用于检查管理权限，其余参数为上传用户及文件流。"""
        return self.upload_image(user_id, filename, source, conference_id)

    def upload_image(self, user_id: int, filename: str | None, source: BinaryIO, conference_id: int | None = None) -> FileUploaded:
        """上传照片或Logo，conference_id有值时检查会议管理权限。"""
        return self.store_upload(user_id, filename, source, 'image', conference_id)

    def store_upload(self, user_id: int, filename: str | None, source: BinaryIO,
                     kind: Literal['image', 'body', 'attachment', 'slides', 'announcement', 'resource'], conference_id: int | None = None) -> FileUploaded:
        """保存上传内容和文件记录，未关联时只允许上传者读取。

        filename为原文件名，source为上传流，kind决定格式和大小检查；最多读取上限加1字节。
        user_id由登录依赖取得；conference_id有值时检查会议管理权限。
        数据库记录或提交失败时，补偿删除本次磁盘文件；返回编号供表单关联。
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
                key = secrets.token_hex(16) + '.' + file_type
                self.storage.write(key, content)
                written = True
                file_id = self.repository.create(connection, name, key, file_type, len(content), user_id)
            return FileUploaded(id=str(file_id), original_name=name, file_type=file_type, size_bytes=len(content))
        except Exception:
            if written and key is not None:
                try:
                    self.storage.remove(key)
                except OSError:
                    logger.error("上传失败后未能清理文件：%s", key)
            raise

    def prepare_logo_link(
        self, connection: DatabaseConnection, file_id: int, user_id: int, organization_id: int | None, previous_id: int | None,
    ) -> None:
        """关联Logo前锁定文件并复查所有权、占用和图片内容。

        connection与单位保存共用事务；previous_id为原Logo，保持原图时允许其他会议管理员编辑单位。
        新关联文件必须由当前用户上传，且不能同时被其他业务占用。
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
        self.repository.keep(connection, file_id)

    def prepare_photo_link(self, connection: DatabaseConnection, file_id: int, user_id: int) -> None:
        """为个人资料关联新照片，检查上传者及文件占用，并取消清理时间。

        connection与资料更新共用事务；当前照片未变时由调用方跳过此方法。
        """
        # 新照片与新Logo使用相同的所有权、引用和图片内容检查
        self.prepare_logo_link(connection, file_id, user_id, None, None)

    def get_content(self, file_id: int, user_id: int | None) -> tuple[FileRecord, Path]:
        """按真实关联判断读取权限，返回内部记录和磁盘位置。

        user_id为空表示访客。个人照片仅本人可读，Logo按会议权限；未关联文件仅上传者可读。
        论文按提交人、会议管理员和有效审稿任务检查，其他关联文件不使用上传者权限兜底。
        """
        with self.database.transaction() as connection:
            record = self.repository.find(connection, file_id)
            if record is None:
                raise BusinessError("FILE_NOT_FOUND", "文件不存在", 404)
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
            if not allowed and not self.repository.has_references(connection, file_id):
                allowed = user_id == record.uploaded_by
            if not allowed or record.file_type not in {"png", "jpg", "jpeg", "pdf", "doc", "docx", "zip", "ppt", "pptx"}:
                raise BusinessError("FILE_FORBIDDEN", "无权访问此文件", 403)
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
        """保存论文前锁定并检查文件，关联成功取消清理，移除文件安排延迟清理。

        connection与论文保存共用事务；paper_id为0表示新登记；previous_ids为旧稿引用。
        final_id用于定稿重新提交，此时不排除原送审稿文件的占用检查。
        user_id为当前账号，body_file_id和attachment_ids分别来自表单的正文编号和补充材料编号。
        不允许引用他人上传、其他业务已使用或缺失的文件；实际内容按用途重新检查。
        """
        previous = previous_ids or set()
        proposed = {int(value) for value in attachment_ids}
        if body_file_id is not None:
            proposed.add(int(body_file_id))
        for file_id in sorted(proposed | previous):
            record = self.repository.find(connection, file_id, for_update=True)
            if record is None:
                raise BusinessError('FILE_NOT_FOUND', '引用的文件不存在，请重新上传', 404)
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
        """清理到期且未关联的文件，返回删除数量。

        每个候选在独立事务中锁定、复查引用，再删除磁盘内容及记录。
        删除失败记录重试时间；已被业务关联的文件取消清理计划。
        """
        if not 1 <= limit <= 1000:
            raise ValueError("单次清理数量须为1～1000")
        with self.database.transaction() as connection:
            candidates = self.repository.expired_ids(connection, limit)
        removed = 0
        for file_id in candidates:
            with self.database.transaction() as connection:
                record = self.repository.find(connection, file_id, for_update=True)
                if record is None or record.cleanup_after is None or record.cleanup_after > datetime.now(timezone.utc):
                    continue
                if self.repository.has_references(connection, file_id):
                    self.repository.keep(connection, file_id)
                    continue
                try:
                    self.storage.remove(record.storage_key)
                except (OSError, ValueError):
                    self.repository.record_cleanup_error(connection, file_id)
                    continue
                self.repository.delete(connection, file_id)
                removed += 1
        return removed
