"""提供论文投稿的资格判定、删除与撤稿。"""

from pydantic import ValidationError
from psycopg2.extensions import connection as DatabaseConnection

from app.core.errors import BusinessError
from app.modules.papers.schemas import PaperDetail, PaperUpdate
from app.modules.papers.service import PaperService
from app.modules.files.documents import BODY_MAX_BYTES


class PaperLifecycleService:
    """处理删除、撤稿和正文截止检查，复用投稿服务的仓储与文件依赖。

    Attributes:
        papers: 本次业务操作涉及的论文资料或分配候选论文。
    """

    def __init__(self, papers: PaperService) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            papers: 本次业务操作涉及的论文资料或分配候选论文。
        """
        self.papers = papers

    def close(self, paper_id: int, user_id: int, expected_etag: str, reason: str | None = None) -> None:
        """允许论文提交人在规定阶段删除或撤回本人论文。

        reason 为 None 时删除并解除文件关联，传入原因时记录撤稿并保留稿件及历史任务。

        Args:
            paper_id: 目标论文编号。
            user_id: 当前登录提交人用户编号。
            expected_etag: 页面读取详情时取得的乐观锁版本。
            reason: None 表示删除论文，传入原因表示撤稿并保留原稿和历史任务。

        Raises:
            BusinessError: 论文不存在或无权访问、论文已发生变化，请刷新详情后重试。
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
        """为已到正文截止时间的会议更新论文送审资格。

        user_id 有值时仅处理该用户投过稿的会议，为 None 时检查所有到期会议。

        Args:
            user_id: 为空时扫描全部到期会议，传入编号时只检查该用户投稿过的会议。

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
        """对指定会议内尚未检查的论文逐篇判定送审资格。

        调用方须持有会议锁并确认正文已截止。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。

        Returns:
            本次操作统计或处理的记录数量。
        """
        pending = self.papers.repository.pending_papers(connection, conference_id)
        for paper_id, submitter_id in pending:
            detail = self.papers.repository.find_owned(connection, paper_id, submitter_id)
            assert detail is not None
            self.papers.repository.save_eligibility(connection, paper_id, self.is_complete(connection, detail, submitter_id))
        return len(pending)

    def is_complete(self, connection: DatabaseConnection, detail: PaperDetail, submitter_id: int) -> bool:
        """检查原稿材料、提交人署名和正文是否满足送审要求。

        按已保存的原稿判断。正文文件必须是合法且可读取的 PDF。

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
