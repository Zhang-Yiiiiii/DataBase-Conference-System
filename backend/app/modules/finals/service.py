"""提供论文定稿的业务操作。"""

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
from app.modules.notifications.mail_service import NotificationService
from app.modules.papers.repository import PaperRepository
from app.modules.reviews.discussion_repository import DiscussionRepository
from app.modules.reviews.discussion_schemas import DiscussionPaper


class FinalService:
    """处理论文定稿的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        files: 提供上传文件校验、访问和清理安排的业务服务。
        notifications: 记录站内通知并生成业务邮件任务的服务。
        papers: 本次业务操作涉及的论文资料或分配候选论文。
        decisions: 处理论文录用决定发布的业务服务。
    """
    def __init__(self, database: Database, repository: FinalRepository, files: FileService,
                 notifications: NotificationService) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
            files: 提供上传文件校验、访问和清理安排的业务服务。
            notifications: 记录站内通知并生成业务邮件任务的服务。
        """
        self.database = database
        self.repository = repository
        self.files = files
        self.notifications = notifications
        self.papers = DiscussionRepository()
        self.decisions = DecisionRepository()

    def context(self, connection: DatabaseConnection, paper_id: int, user_id: int,
                conference_id: int | None = None) -> DiscussionPaper:
        """查询有权限查看或处理的已录用论文定稿资料。

        conference_id 为空时按作者入口查找，传入时按管理员入口查找。仅已公开录用结果的论文可进入定稿流程。

        Args:
            connection: 外层事务连接。
            paper_id: 目标论文编号。
            user_id: 当前登录用户编号。
            conference_id: 为 None 时按作者提交人鉴权；有值时按该会议管理员鉴权。

        Returns:
            锁定后的论文上下文对象 DiscussionPaper（退出后仍保留只读访问）。

        Raises:
            BusinessError: 论文不存在或无权访问定稿、录用结果发布后开放定稿。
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
        """整理定稿内容、署名和检查历史供作者或管理员查看。

        同时返回当前可提交或可检查的状态。

        Args:
            connection: 当前事务连接。
            paper: 已锁定的论文上下文。
            now: 数据库当前时间。

        Returns:
            包含内容版本、状态机结果、有效期限与文件展示信息的 FinalResponse。
        """
        record = self.repository.find(connection, paper.id)
        checks = self.repository.checks(connection, paper.id)
        original = PaperRepository().find_owned(connection, paper.id, paper.submitter_id)
        assert original is not None
        decision = self.decisions.load(connection, paper)
        # 尚未提交定稿时，以原稿标题与摘要作为初始表单默认值
        content = FinalContent.model_validate({name: getattr(record, name) for name in FinalContent.model_fields}) if record else FinalContent(
            title_zh=original.title_zh, title_en=original.title_en, abstract_zh=original.abstract_zh, abstract_en=original.abstract_en)
        # 仅当存在针对当前 content_version 的检查记录时，才视为已检查
        current = next((item for item in checks if record and item.checked_version == record.content_version), None)
        status: Literal['not_submitted', 'pending', 'passed', 'returned'] = 'not_submitted' if record is None else 'pending' if current is None else 'passed' if current.result == 'pass' else 'returned'
        revision_due = record.special_revision_due_at if record else None
        # 退回且设置了特殊修改期限时，取常规截止与特殊期限中的较晚者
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
        """返回文件展示信息，磁盘路径保留在服务端。

        Args:
            connection: 调用方当前的数据库连接。
            file_id: 关联的上传文件编号。

        Returns:
            已上传文件的编号、原始文件名、实际格式及大小。
        """
        record = self.files.repository.find(connection, int(file_id))
        assert record is not None
        return FileUploaded(id=file_id, original_name=record.original_name, file_type=record.file_type, size_bytes=record.size_bytes)

    def read(self, paper_id: int, user_id: int, conference_id: int | None = None) -> FinalResponse:
        """查看指定论文当前定稿内容与各轮检查结果。

        conference_id 有值时使用管理员入口，否则使用作者入口。

        Args:
            paper_id: 目标论文的编号。
            user_id: 目标用户账号的编号。
            conference_id: 为空时按作者权限查看，传入编号时按管理员权限查看。

        Returns:
            供界面展示的业务详情和当前可执行的操作。
        """
        with self.database.transaction() as connection:
            paper = self.context(connection, paper_id, user_id, conference_id)
            return self.response(connection, paper, self.database.now(connection))

    def upload(self, paper_id: int, user_id: int, purpose: PaperFilePurpose, filename: str | None, source: BinaryIO) -> FileUploaded:
        """录用作者上传待提交的定稿正文或补充材料。

        此处上传的文件供后续提交选择，已提交的定稿仍保持原状。

        Args:
            paper_id: 目标论文编号。
            user_id: 当前登录提交人用户编号。
            purpose: 文件用途（正文或补充材料）。
            filename: 上传的原始文件名。
            source: 文件二进制内容流。

        Returns:
            上传完成的文件元数据（含文件编号）。
        """
        state = self.read(paper_id, user_id)
        self.require_submit(state)
        return self.files.store_upload(user_id, filename, source, purpose)

    @staticmethod
    def require_submit(state: FinalResponse) -> None:
        """只有未提交或已退回且期限有效时允许提交。

        Args:
            state: 用于本次判断的业务状态和关联资料。
        """
        if not state.can_submit:
            raise BusinessError('FINAL_LOCKED', state.lock_reason or '当前不能提交定稿', 409)

    @staticmethod
    def same_content(left: FinalContent, right: FinalContent) -> bool:
        """附件顺序不影响定稿内容，用于识别同一次提交的网络重试。

        Args:
            left: 用于比较的当前定稿版本。
            right: 用于比较的此次提交内容。

        Returns:
            比较结果，相同稿件以不同顺序列出附件时也视为一致。
        """
        a = left.model_dump()
        b = right.model_dump()
        a['attachment_file_ids'] = sorted(left.attachment_file_ids)
        b['attachment_file_ids'] = sorted(right.attachment_file_ids)
        return a == b

    def submit(self, paper_id: int, user_id: int, form: FinalSubmit) -> FinalResponse:
        """录用作者首次提交定稿或补交退回后修改的版本。

        每次有效提交产生新的轮次，沿用原稿的作者及署名单位。

        Args:
            paper_id: 目标论文编号。
            user_id: 当前登录提交人用户编号。
            form: 定稿表单，其中 expected_version 为前端读取到的轮次（首次为 0）。

        Returns:
            提交后的最新定稿状态 FinalResponse。

        Raises:
            BusinessError: 定稿已有新的提交，请重新加载。
        """
        with self.database.transaction() as connection:
            paper = self.context(connection, paper_id, user_id)
            now = self.database.now(connection)
            state = self.response(connection, paper, now)
            content = FinalContent.model_validate(form.model_dump(exclude={'expected_version'}))
            # 幂等重放：若上一轮已成功但响应丢失，内容一致时直接返回当前结果，避免重复递增轮次
            if not paper.stopped and form.expected_version == state.content_version - 1 and self.same_content(content, state.content):
                return state
            if form.expected_version != state.content_version:
                raise BusinessError('FINAL_CONFLICT', '定稿已有新的提交，请重新加载', 409)
            self.require_submit(state)
            previous = {int(value) for value in state.content.attachment_file_ids}
            if state.content.body_file_id:
                previous.add(int(state.content.body_file_id))
            # 传入 final_id 而非 paper_id，防止直接复用原送审稿文件绕过重新上传校验
            self.files.prepare_paper_files(connection, user_id, form.body_file_id, form.attachment_file_ids,
                                           previous_ids=previous, final_id=paper_id)
            self.repository.save(connection, paper_id, form, now)
            return self.response(connection, paper, now)

    def check(self, conference_id: int, paper_id: int, user_id: int, form: FinalCheckInput) -> FinalResponse:
        """会议管理员检查当前轮次定稿并给出处理结果。

        通过后定稿锁定。退回时开放作者修改并发送站内通知。

        Args:
            conference_id: 目标会议编号。
            paper_id: 目标论文编号。
            user_id: 当前操作的会议管理员用户编号。
            form: 检查结论表单（含 expected_version、通过/退回结果、原因及可选特殊修改期限）。

        Returns:
            检查完成后的最新定稿状态 FinalResponse。

        Raises:
            BusinessError: 论文已退出，不能检查定稿、当前提交轮次已变化，请重新查看定稿、当前定稿已检查或尚未提交。
        """
        with self.database.transaction() as connection:
            paper = self.context(connection, paper_id, user_id, conference_id)
            now = self.database.now(connection)
            state = self.response(connection, paper, now)
            if paper.stopped:
                raise BusinessError('FINAL_LOCKED', '论文已退出，不能检查定稿', 409)
            # 防止管理员查看旧版本时作者恰好提交了新版本导致错审
            if form.expected_version != state.content_version:
                raise BusinessError('FINAL_CONFLICT', '当前提交轮次已变化，请重新查看定稿', 409)
            # 幂等重放：相同结论与期限重复提交时直接返回当前状态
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
            # 退回结论、站内消息与邮件入队共用同一事务，任一步失败整体回滚
            if form.result == 'return':
                message_id = self.repository.notify_return(connection, paper, check_id)
                self.notifications.enqueue_notice(connection, f'final-returned:{check_id}', message_id, paper.email,
                    '学术会议系统：定稿需要修改', f'论文 {paper.paper_number} 的定稿已退回，请登录系统查看原因和修改期限。', now + timedelta(days=7))
            return self.response(connection, paper, now)
