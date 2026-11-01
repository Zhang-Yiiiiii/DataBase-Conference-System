from datetime import datetime
import secrets
from typing import BinaryIO

from psycopg2.errors import UniqueViolation
from psycopg2.extensions import connection as DatabaseConnection

from app.core.errors import BusinessError
from app.core.database import Database
from app.modules.conferences.repository import ConferenceRepository
from app.modules.conferences.schemas import ConferenceTimeline
from app.modules.papers.schemas import PaperCreate, PaperRegistered, PaperDetail, PaperList, PaperUpdate, PaperForm
from app.modules.papers.repository import PaperRepository
from app.modules.users.repository import UserRepository
from app.modules.users.types import ProfileRecord
from app.modules.files.service import FileService
from app.modules.files.documents import PaperFilePurpose
from app.modules.files.schemas import FileUploaded


class PaperService:
    def __init__(self, database: Database, repository: PaperRepository,
                 conferences: ConferenceRepository, users: UserRepository, files: FileService) -> None:
        self.database = database
        self.repository = repository
        self.conferences = conferences
        self.users = users
        self.files = files

    def upload_file(self, conference_id: int, user_id: int, purpose: PaperFilePurpose,
                    filename: str | None, source: BinaryIO, paper_id: int | None = None) -> FileUploaded:
        """检查投稿窗口后上传文件，返回编号供登记或保存原稿时关联。

        conference_id为目标会议，user_id为当前账号；purpose区分正文与补充材料，filename和source为上传文件名及内容流。
        paper_id为空按新登记窗口检查；有值时要求本人论文属于目标会议且仍可修改。
        上传和正式保存分开，保存时会在事务内再次检查时间及文件权限。
        """
        with self.database.transaction() as connection:
            conference = self.conferences.get_timeline(connection, conference_id, for_update=True)
            if conference is None:
                raise BusinessError('CONFERENCE_NOT_FOUND', '会议不存在', 404)
            if paper_id is None:
                self.validate_registration_window(conference, self.database.now(connection))
            else:
                if not self.repository.lock_owned(connection, paper_id, user_id):
                    raise BusinessError('PAPER_NOT_FOUND', '论文不存在或无权访问', 404)
                current = self.repository.find_owned(connection, paper_id, user_id)
                assert current is not None
                if current.conference_id != str(conference_id):
                    raise BusinessError('PAPER_NOT_FOUND', '论文不属于该会议', 404)
                self.validate_edit_window(conference, current, self.database.now(connection))
            if self.conferences.has_published_assignments(connection, conference_id):
                raise BusinessError('PAPER_LOCKED', '评审分配已发布，不能上传原稿文件', 409)
        return self.files.store_upload(user_id, filename, source, purpose)

    def get_owned(self, paper_id: int, user_id: int) -> PaperDetail:
        """按会话用户读取本人论文，非本人、不存在及已删除统一返回404。"""
        with self.database.transaction() as connection:
            # 详情分多次查询，短暂锁定主记录，避免读取期间作者列表和版本发生变化
            if not self.repository.lock_owned(connection, paper_id, user_id):
                raise BusinessError('PAPER_NOT_FOUND', '论文不存在或无权访问', 404)
            detail = self.repository.find_owned(connection, paper_id, user_id)
            if detail is None:
                raise BusinessError('PAPER_NOT_FOUND', '论文不存在或无权访问', 404)
            self.fill_edit_permissions(connection, detail)
            return detail

    def fill_edit_permissions(self, connection: DatabaseConnection, detail: PaperDetail) -> None:
        """补充页面编辑提示及文件展示信息；保存时仍会重新检查权限和时间。"""
        conference = self.conferences.get_timeline(connection, int(detail.conference_id))
        assert conference is not None
        detail.submission_opens_at = conference.submission_opens_at
        detail.abstract_due_at = conference.abstract_due_at
        detail.paper_due_at = conference.paper_due_at
        now = self.database.now(connection)
        active = detail.withdrawn_at is None and detail.exited_at is None
        published = self.repository.decision_published(connection, int(detail.id))
        decision_time = self.repository.effective_decision_time(connection,int(detail.id))
        detail.can_delete = bool(active and not published and conference.abstract_due_at and now < conference.abstract_due_at
                                 and not self.conferences.has_published_assignments(connection, int(detail.conference_id)))
        detail.can_withdraw = bool(active and conference.abstract_due_at and decision_time
                                   and conference.abstract_due_at <= now < decision_time and not published)
        detail.authors_locked = conference.abstract_due_at is None or now >= conference.abstract_due_at
        detail.can_edit = bool(conference.submission_opens_at and conference.abstract_due_at and conference.paper_due_at
                               and conference.submission_opens_at <= now < conference.paper_due_at
                               and detail.withdrawn_at is None and detail.exited_at is None
                               and not self.conferences.has_published_assignments(connection, int(detail.conference_id)))
        file_ids = detail.attachment_file_ids + ([detail.body_file_id] if detail.body_file_id else [])
        for file_id in file_ids:
            record = self.files.repository.find(connection, int(file_id))
            assert record is not None
            info = FileUploaded(id=str(record.id), original_name=record.original_name, file_type=record.file_type, size_bytes=record.size_bytes)
            if file_id == detail.body_file_id:
                detail.body_file = info
            else:
                detail.attachments.append(info)

    def update(self, paper_id: int, user_id: int, data: PaperUpdate, expected_etag: str) -> PaperDetail:
        """按版本和投稿阶段修改原稿，会议、论文和写入均在同一事务中。

        user_id来自会话；expected_etag为页面读取的论文版本。
        会议下架不撤销已有投稿权限，正文截止及退出状态仍禁止修改。
        """
        with self.database.transaction() as connection:
            existing = self.repository.find_owned(connection, paper_id, user_id)
            if existing is None:
                raise BusinessError('PAPER_NOT_FOUND', '论文不存在或无权访问', 404)
            conference = self.conferences.get_timeline(connection, int(existing.conference_id), for_update=True)
            assert conference is not None
            if not self.repository.lock_owned(connection, paper_id, user_id):
                raise BusinessError('PAPER_NOT_FOUND', '论文不存在或无权访问', 404)
            current = self.repository.find_owned(connection, paper_id, user_id)
            assert current is not None
            if expected_etag != f'"{current.updated_at.isoformat()}"':
                raise BusinessError('PAPER_CONFLICT', '论文已被修改，请加载最新内容后重试', 409)
            self.validate_update(conference, current, data, self.database.now(connection))
            if self.conferences.has_published_assignments(connection, int(current.conference_id)):
                raise BusinessError('PAPER_LOCKED', '评审分配已发布，原稿不能修改', 409)
            user = self.users.find_by_id(connection, user_id, for_update=True)
            user_ids = self.validate_submitter(user, data)
            user_ids.update(self.users.find_verified_ids_by_emails(connection, [author.email for author in data.authors]))
            previous_files = {int(value) for value in current.attachment_file_ids}
            if current.body_file_id:
                previous_files.add(int(current.body_file_id))
            self.files.prepare_paper_files(connection, user_id, data.body_file_id, data.attachment_file_ids, paper_id, previous_files)
            self.repository.update_content(connection, current, data, user_ids)
            updated = self.repository.find_owned(connection, paper_id, user_id)
            assert updated is not None
            self.fill_edit_permissions(connection, updated)
            return updated

    @staticmethod
    def validate_update(conference: ConferenceTimeline, current: PaperDetail, data: PaperUpdate, now: datetime) -> None:
        """检查修改窗口、已有ID归属和摘要截止后的作者身份锁定。

        current为锁定后的旧稿，data为完整新表单；只允许使用本论文已有ID或新建项目。
        作者次序、拼音、单位及通讯身份允许修改到正文截止。
        """
        PaperService.validate_edit_window(conference, current, now)
        old_authors = {author.id: author for author in current.authors}
        new_ids = {author.id for author in data.authors if author.id is not None}
        old_units = {unit.id for unit in current.affiliations}
        if not new_ids.issubset(old_authors) or any(unit.id is not None and unit.id not in old_units for unit in data.affiliations):
            raise BusinessError('PAPER_ITEM_NOT_FOUND', '作者或单位编号不属于本论文', 422)
        assert conference.abstract_due_at is not None
        if now >= conference.abstract_due_at:
            if new_ids != set(old_authors) or any(author.id is None for author in data.authors):
                raise BusinessError('AUTHORS_LOCKED', '摘要截止后不能增删或替换作者', 409)
            for author in data.authors:
                assert author.id is not None
                old = old_authors[author.id]
                if author.name != old.name or author.email != old.email:
                    raise BusinessError('AUTHORS_LOCKED', '摘要截止后不能修改作者姓名或邮箱', 409)

    @staticmethod
    def validate_edit_window(conference: ConferenceTimeline, current: PaperDetail, now: datetime) -> None:
        """上传和保存原稿共用时间及状态检查，会议下架不取消已有编辑权限。"""
        if current.withdrawn_at is not None or current.exited_at is not None:
            raise BusinessError('PAPER_LOCKED', '已撤稿或退出的论文不能修改', 409)
        if conference.submission_opens_at is None or conference.abstract_due_at is None or conference.paper_due_at is None:
            raise BusinessError('SUBMISSION_TIME_NOT_CONFIGURED', '会议尚未配置完整的投稿时间', 409)
        if not conference.submission_opens_at <= now < conference.paper_due_at:
            raise BusinessError('PAPER_LOCKED', '当前不在原稿修改时间内', 409)

    def list_owned(self, user_id: int, page: int = 1, page_size: int = 10) -> PaperList:
        """返回本人投稿分页，user_id取自会话，page从1开始。"""
        if page < 1 or not 1 <= page_size <= 100:
            raise BusinessError('INVALID_PAGINATION', '分页参数不合法', 422)
        with self.database.transaction() as connection:
            items = self.repository.list_owned(connection, user_id, page_size, (page - 1) * page_size)
            total = self.repository.count_owned(connection, user_id)
        return PaperList(items=items, total=total, page=page, page_size=page_size)

    def register(self, conference_id: int, user_id: int, data: PaperCreate) -> PaperRegistered:
        """在同一事务中登记论文、单位、作者和关键词，返回论文编号。

        conference_id来自目标会议，user_id须由已完成首次改密的登录会话提供。
        data为已校验的表单，正文允许后补；文件在同一事务内校验并关联。
        仅正式编号碰撞时重新生成并重试，其他写入错误直接回滚并抛出。
        """
        for _ in range(3):
            paper_number = secrets.token_hex(8).upper()
            inserting_paper = False
            try:
                with self.database.transaction() as connection:
                    # 与管理员的时间调整使用同一会议行锁，取得锁后再判断当前时间
                    conference = self.conferences.get_timeline(connection, conference_id, for_update=True)
                    if conference is None:
                        raise BusinessError('CONFERENCE_NOT_FOUND', '会议不存在', 404)
                    self.validate_registration_window(conference, self.database.now(connection))
                    if self.conferences.has_published_assignments(connection, conference_id):
                        raise BusinessError('REGISTRATION_CLOSED', '评审分配已发布，不能登记新论文', 409)

                    user = self.users.find_by_id(connection, user_id, for_update=True)
                    user_ids = self.validate_submitter(user, data)
                    user_ids.update(self.users.find_verified_ids_by_emails(connection, [author.email for author in data.authors]))
                    self.files.prepare_paper_files(connection, user_id, data.body_file_id, data.attachment_file_ids)

                    inserting_paper = True
                    paper_id = self.repository.create(connection, conference_id, user_id, paper_number, data)
                    inserting_paper = False
                    unit_ids = self.repository.create_affiliations(connection, paper_id, data.affiliations)
                    self.repository.create_authors(connection, paper_id, data.authors, unit_ids, user_ids)
                    self.repository.create_keywords(connection, paper_id, data.keywords)
                    self.repository.create_attachments(connection, paper_id, data.attachment_file_ids)
                return PaperRegistered(id=str(paper_id), paper_number=paper_number)
            except UniqueViolation:
                # 此时transaction已回滚；不能在失败事务里继续执行SQL
                if not inserting_paper:
                    raise
                # openGauss异常不一定携带约束名，使用新事务确认是否为编号碰撞
                with self.database.transaction() as connection:
                    number_taken = self.repository.number_exists(connection, paper_number)
                if not number_taken:
                    raise
        raise BusinessError('PAPER_NUMBER_UNAVAILABLE', '暂时无法生成论文编号，请稍后重试', 503)

    @staticmethod
    def validate_submitter(user: ProfileRecord | None, data: PaperForm) -> dict[str, int]:
        """检查提交人资料及署名，返回提交人邮箱到账号ID的映射。

        user须由服务层按会话用户编号查询；data为已校验的登记表单。
        其他作者的账号关联后续单独查询，本方法不要求其他作者已注册。
        """
        if user is None:
            raise BusinessError('USER_NOT_FOUND', '用户不存在', 404)

        required = [
            ('姓名', user['name']), ('性别', user['gender']),
            ('学历', user['education']), ('职称', user['professional_title']),
            ('电话', user['phone']), ('工作单位', user['institution']),
            ('二级单位', user['department']), ('邮编', user['postal_code']),
        ]
        missing = [label for label, value in required if value is None or not value.strip()]
        if missing:
            raise BusinessError('PROFILE_INCOMPLETE', '投稿前请补充个人资料：' + '、'.join(missing), 422)

        # 账号与作者邮箱均按项目规则规范化，不根据姓名判断是否为本人
        email = user['email'].strip().lower()
        if not any(author.email == email for author in data.authors):
            raise BusinessError('SUBMITTER_NOT_AUTHOR', '署名作者中必须包含当前登录账号的邮箱', 422)
        return {email: user['id']}

    @staticmethod
    def validate_registration_window(conference: ConferenceTimeline, now: datetime) -> None:
        """检查会议当前是否允许登记新论文。

        conference为事务内查询的会议时间线，now由服务端在取得会议锁后读取，须带时区。
        投稿开始时刻允许登记，摘要截止时刻停止登记；不满足条件时抛出业务异常。
        """
        if not conference.is_published:
            raise BusinessError('CONFERENCE_NOT_PUBLIC', '该会议尚未公开，不能登记论文', 403)

        opens_at = conference.submission_opens_at
        closes_at = conference.abstract_due_at
        if opens_at is None or closes_at is None:
            raise BusinessError('SUBMISSION_TIME_NOT_CONFIGURED', '会议尚未配置完整的投稿时间', 409)
        if now < opens_at:
            raise BusinessError('SUBMISSION_NOT_STARTED', '投稿尚未开始', 409)
        if now >= closes_at:
            raise BusinessError('REGISTRATION_CLOSED', '摘要截止时间已到，不能登记新论文', 409)
