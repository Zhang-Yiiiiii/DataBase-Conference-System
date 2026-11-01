from datetime import datetime, timedelta
from typing import BinaryIO, Literal
from psycopg2.extensions import connection as DatabaseConnection
from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.decisions.repository import DecisionRepository
from app.modules.files.service import FileService
from app.modules.files.documents import PaperFilePurpose
from app.modules.files.schemas import FileUploaded
from app.modules.finals.repository import FinalRepository
from app.modules.finals.schemas import FinalContent, FinalSubmit, FinalCheckInput, FinalResponse, FinalCheck
from app.modules.notifications.service import NotificationService
from app.modules.papers.repository import PaperRepository
from app.modules.reviews.discussion_repository import DiscussionRepository
from app.modules.reviews.discussion_schemas import DiscussionPaper


class FinalService:
    def __init__(self, database: Database, repository: FinalRepository, files: FileService,
                 notifications: NotificationService) -> None:
        self.database = database
        self.repository = repository
        self.files = files
        self.notifications = notifications
        self.papers = DiscussionRepository()
        self.decisions = DecisionRepository()

    def context(self, connection: DatabaseConnection, paper_id: int, user_id: int,
                conference_id: int | None = None) -> DiscussionPaper:
        """锁定会议和论文并检查入口权限，返回后续共用的论文资料。

        conference_id为空时检查提交人，有值时检查该会议管理员。
        定稿入口仅对已发布录用的论文开放；退出后保留只读记录。
        """
        paper = self.papers.paper(connection, paper_id)
        allowed = paper is not None and (paper.submitter_id == user_id if conference_id is None else
                    paper.conference_id == conference_id and self.papers.is_admin(connection, conference_id, user_id))
        if not allowed or paper is None:
            raise BusinessError('FINAL_NOT_FOUND', '论文不存在或无权访问定稿', 404)
        decision = self.decisions.load(connection, paper).record
        if decision is None or decision.published_at is None or decision.decision != 'accept':
            raise BusinessError('FINAL_NOT_AVAILABLE', '录用结果发布后开放定稿', 404)
        return paper

    def response(self, connection: DatabaseConnection, paper: DiscussionPaper, now: datetime) -> FinalResponse:
        """组合当前定稿、锁定署名和检查记录，并计算作者与管理员可执行操作。"""
        record = self.repository.find(connection, paper.id)
        checks = self.repository.checks(connection, paper.id)
        original = PaperRepository().find_owned(connection, paper.id, paper.submitter_id)
        assert original is not None
        decision = self.decisions.load(connection, paper)
        content = FinalContent.model_validate({name: getattr(record, name) for name in FinalContent.model_fields}) if record else FinalContent(
            title_zh=original.title_zh, title_en=original.title_en, abstract_zh=original.abstract_zh, abstract_en=original.abstract_en)
        current = next((item for item in checks if record and item.checked_version == record.content_version), None)
        status: Literal['not_submitted', 'pending', 'passed', 'returned'] = 'not_submitted' if record is None else 'pending' if current is None else 'passed' if current.result == 'pass' else 'returned'
        revision_due = record.special_revision_due_at if record else None
        due = max(decision.final_due_at, revision_due) if status == 'returned' and revision_due else decision.final_due_at
        reason = None
        if paper.stopped:
            reason = '论文已退出，定稿只读'
        elif status == 'pending':
            reason = '定稿已正式提交，等待管理员检查'
        elif status == 'passed':
            reason = '定稿检查已通过'
        elif now >= due:
            reason = '定稿提交期限已到'
        body = self.file_info(connection, content.body_file_id) if content.body_file_id else None
        return FinalResponse(paper_id=str(paper.id), paper_number=paper.paper_number, content=content,
            content_version=record.content_version if record else 0, status=status,
            submitted_at=record.submitted_at if record else None, due_at=due, special_revision_due_at=revision_due,
            can_submit=reason is None, can_check=not paper.stopped and status == 'pending', lock_reason=reason,
            authors=original.authors, affiliations=original.affiliations, body_file=body,
            attachments=[self.file_info(connection, file_id) for file_id in content.attachment_file_ids], checks=checks)

    def file_info(self, connection: DatabaseConnection, file_id: str) -> FileUploaded:
        """返回文件展示信息，磁盘路径保留在服务端。"""
        record = self.files.repository.find(connection, int(file_id))
        assert record is not None
        return FileUploaded(id=file_id, original_name=record.original_name, file_type=record.file_type, size_bytes=record.size_bytes)

    def read(self, paper_id: int, user_id: int, conference_id: int | None = None) -> FinalResponse:
        """读取定稿页面，conference_id有值时使用管理员入口。"""
        with self.database.transaction() as connection:
            paper = self.context(connection, paper_id, user_id, conference_id)
            return self.response(connection, paper, self.database.now(connection))

    def upload(self, paper_id: int, user_id: int, purpose: PaperFilePurpose, filename: str | None, source: BinaryIO) -> FileUploaded:
        """可提交阶段上传暂存文件，正式提交时再次检查状态和文件归属。

        purpose决定正文或补充材料校验；filename与source来自上传请求。
        上传成功只返回文件编号，尚未改变当前正式定稿。
        """
        state = self.read(paper_id, user_id)
        self.require_submit(state)
        return self.files.store_upload(user_id, filename, source, purpose)

    @staticmethod
    def require_submit(state: FinalResponse) -> None:
        """只有未提交或已退回且期限有效时允许提交。"""
        if not state.can_submit:
            raise BusinessError('FINAL_LOCKED', state.lock_reason or '当前不能提交定稿', 409)

    @staticmethod
    def same_content(left: FinalContent, right: FinalContent) -> bool:
        """附件顺序不影响定稿内容，用于识别同一次提交的网络重试。"""
        a = left.model_dump()
        b = right.model_dump()
        a['attachment_file_ids'] = sorted(left.attachment_file_ids)
        b['attachment_file_ids'] = sorted(right.attachment_file_ids)
        return a == b

    def submit(self, paper_id: int, user_id: int, form: FinalSubmit) -> FinalResponse:
        """正式提交并锁定定稿，退回后重交形成下一轮待检查。

        form.expected_version来自读取结果，首次为0。相同旧请求返回已有提交；
        每次新的正式提交递增轮次，即使退回后只确认材料而未更换文件。
        """
        with self.database.transaction() as connection:
            paper = self.context(connection, paper_id, user_id)
            now = self.database.now(connection)
            state = self.response(connection, paper, now)
            content = FinalContent.model_validate(form.model_dump(exclude={'expected_version'}))
            # 上一轮请求已成功但响应丢失时，返回原结果，避免重复生成提交轮次。
            if not paper.stopped and form.expected_version == state.content_version - 1 and self.same_content(content, state.content):
                return state
            if form.expected_version != state.content_version:
                raise BusinessError('FINAL_CONFLICT', '定稿已有新的提交，请重新加载', 409)
            self.require_submit(state)
            previous = {int(value) for value in state.content.attachment_file_ids}
            if state.content.body_file_id:
                previous.add(int(state.content.body_file_id))
            self.files.prepare_paper_files(connection, user_id, form.body_file_id, form.attachment_file_ids,
                                           previous_ids=previous, final_id=paper_id)
            self.repository.save(connection, paper_id, form, now)
            return self.response(connection, paper, now)

    def check(self, conference_id: int, paper_id: int, user_id: int, form: FinalCheckInput) -> FinalResponse:
        """管理员检查当前待检查轮次，通过锁定，退回开放修改。

        expected_version是管理员打开的提交轮次；退回原因必填，截止后退回须给未来期限。
        检查、退回消息和邮件入队在同一事务提交，失败整体回滚。
        """
        with self.database.transaction() as connection:
            paper = self.context(connection, paper_id, user_id, conference_id)
            now = self.database.now(connection)
            state = self.response(connection, paper, now)
            if paper.stopped:
                raise BusinessError('FINAL_LOCKED', '论文已退出，不能检查定稿', 409)
            if form.expected_version != state.content_version:
                raise BusinessError('FINAL_CONFLICT', '当前提交轮次已变化，请重新查看定稿', 409)
            existing: FinalCheck | None = next((item for item in state.checks if item.checked_version == state.content_version), None)
            if existing and (existing.result, existing.comment, state.special_revision_due_at) == (form.result, form.comment, form.special_revision_due_at):
                return state
            if not state.can_check:
                raise BusinessError('FINAL_CHECK_LOCKED', '当前定稿已检查或尚未提交', 409)
            if form.result == 'return':
                deadline = form.special_revision_due_at
                if deadline is not None and deadline <= now:
                    raise BusinessError('INVALID_REVISION_DUE', '修改期限必须晚于当前时间', 422)
                if now >= state.due_at and deadline is None:
                    raise BusinessError('REVISION_DUE_REQUIRED', '定稿截止后退回需要设置新的修改期限', 422)
            check_id = self.repository.add_check(connection, paper_id, user_id, form, now)
            if form.result == 'return':
                message_id = self.repository.notify_return(connection, paper, check_id)
                self.notifications.enqueue_notice(connection, f'final-returned:{check_id}', message_id, paper.email,
                    '学术会议系统：定稿需要修改', f'论文 {paper.paper_number} 的定稿已退回，请登录系统查看原因和修改期限。', now + timedelta(days=7))
            return self.response(connection, paper, now)
