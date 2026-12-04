from pydantic import ValidationError
from psycopg2.extensions import connection as DatabaseConnection

from app.core.errors import BusinessError
from app.modules.papers.schemas import PaperDetail, PaperUpdate
from app.modules.papers.service import PaperService
from app.modules.files.documents import BODY_MAX_BYTES


class PaperLifecycleService:
    """处理删除、撤稿和正文截止检查，复用投稿服务的仓储与文件依赖。"""

    def __init__(self, papers: PaperService) -> None:
        self.papers = papers

    def close(self, paper_id: int, user_id: int, expected_etag: str, reason: str | None = None) -> None:
        """执行论文逻辑删除或撤稿（在会议锁与论文锁内校验版本及阶段）。

        删除会解除文件关联并安排延迟清理；撤稿仅记录撤稿事实，保留原稿及历史评审任务。

        Args:
            paper_id: 目标论文编号。
            user_id: 当前登录提交人用户编号。
            expected_etag: 页面读取详情时取得的乐观锁版本。
            reason: 为 None 时执行删除；非空时作为撤稿原因执行撤稿。

        Raises:
            BusinessError: 论文不存在/非本人(404)、版本冲突或当前阶段不允许操作(409)、
                撤稿原因为空白(422)时抛出。
        """
        service = self.papers
        with service.database.transaction() as connection:
            existing = service.repository.find_owned(connection, paper_id, user_id)
            if existing is None:
                raise BusinessError('PAPER_NOT_FOUND', '论文不存在或无权访问', 404)
            # 先锁会议再锁论文，避免与截止判定或时间线调整发生死锁
            service.conferences.get_timeline(connection, int(existing.conference_id), for_update=True)
            if not service.repository.lock_owned(connection, paper_id, user_id):
                raise BusinessError('PAPER_NOT_FOUND', '论文不存在或无权访问', 404)
            current = service.repository.find_owned(connection, paper_id, user_id)
            assert current is not None
            if expected_etag != f'"{current.updated_at.isoformat()}"':
                raise BusinessError('PAPER_CONFLICT', '论文已发生变化，请刷新详情后重试', 409)
            service.fill_edit_permissions(connection, current)
            if not (current.can_delete if reason is None else current.can_withdraw):
                raise BusinessError('PAPER_ACTION_UNAVAILABLE', '当前阶段不允许删除或撤稿，请刷新详情查看', 409)
            if reason is not None and not reason.strip():
                raise BusinessError('WITHDRAWAL_REASON_REQUIRED', '请填写撤稿原因', 422)
            # 逻辑删除时释放正文与附件关联并标记 24 小时后清理；撤稿则保留文件
            if reason is None:
                previous = {int(value) for value in current.attachment_file_ids}
                if current.body_file_id:
                    previous.add(int(current.body_file_id))
                service.files.prepare_paper_files(connection, user_id, None, [], paper_id, previous)
            service.repository.close_paper(connection, paper_id, reason)

    def check_due(self, user_id: int | None = None) -> int:
        """扫描已过正文截止时间的会议，批量判定其中 pending 论文的送审资格。

        每个会议使用独立事务并锁定时间线后复查截止时间，避免跨会议长事务。

        Args:
            user_id: 可选；传入时仅检查该用户投稿过的会议，为 None 时检查全部会议。

        Returns:
            本次实际完成资格判定的论文篇数。
        """
        service = self.papers
        with service.database.transaction() as connection:
            conferences = service.repository.due_conferences(connection, user_id)
        checked = 0
        for conference_id in conferences:
            with service.database.transaction() as connection:
                conference = service.conferences.get_timeline(connection, conference_id, for_update=True)
                # 取得会议锁后再次核对截止时间，防止管理员刚刚延期
                if conference is None or conference.paper_due_at is None or service.database.now(connection) < conference.paper_due_at:
                    continue
                checked += self.check_pending(connection, conference_id)
        return checked

    def check_pending(self, connection: DatabaseConnection, conference_id: int) -> int:
        """在调用方已持会议锁的事务内，逐篇判定 pending 论文的送审资格。"""
        pending = self.papers.repository.pending_papers(connection, conference_id)
        for paper_id, submitter_id in pending:
            detail = self.papers.repository.find_owned(connection, paper_id, submitter_id)
            assert detail is not None
            self.papers.repository.save_eligibility(connection, paper_id, self.is_complete(connection, detail, submitter_id))
        return len(pending)

    def is_complete(self, connection: DatabaseConnection, detail: PaperDetail, submitter_id: int) -> bool:
        """依据已保存原稿校验必填信息、本人署名与正文 PDF 实体，判定是否具备送审资格。

        不复查提交人后续修改的个人资料；任何校验失败或文件不可读均返回 False。

        Args:
            connection: 与截止判定共用的事务连接。
            detail: 已锁定的论文原稿详情。
            submitter_id: 论文提交人用户编号。

        Returns:
            论文完整且正文 PDF 合法可读时返回 True，否则返回 False。
        """
        if detail.withdrawn_at or detail.exited_at or not detail.body_file_id:
            return False
        try:
            # 复用 PaperUpdate 模型统一校验标题、摘要、作者、单位及 3～5 组关键词
            PaperUpdate.model_validate({
                'paper_type': detail.paper_type, 'title_zh': detail.title_zh, 'title_en': detail.title_en,
                'abstract_zh': detail.abstract_zh, 'abstract_en': detail.abstract_en,
                'body_file_id': detail.body_file_id, 'attachment_file_ids': detail.attachment_file_ids,
                'keywords': [keyword.model_dump() for keyword in detail.keywords],
                'affiliations': [{**unit.model_dump(), 'client_key': unit.id} for unit in detail.affiliations],
                'authors': [{**author.model_dump(exclude={'affiliation_ids'}), 'affiliation_keys': author.affiliation_ids} for author in detail.authors],
            })
            user = self.papers.users.find_by_id(connection, submitter_id)
            if user is None or not any(author.email == user['email'] for author in detail.authors):
                return False
            # 读取磁盘上的实际正文文件并校验魔数与大小上限，防止空文件或损坏 PDF 进入送审
            record = self.papers.files.repository.find(connection, int(detail.body_file_id))
            if record is None:
                return False
            with self.papers.files.storage.path(record.storage_key).open('rb') as stream:
                content = stream.read(BODY_MAX_BYTES + 1)
            self.papers.files.documents.validate(record.original_name, content, 'body')
            return True
        except (ValidationError, BusinessError, OSError, ValueError):
            return False
