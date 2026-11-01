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
        """删除或撤稿，在会议锁与论文锁内检查版本后更新。

        user_id来自登录会话；expected_etag来自当前详情；reason为空表示删除，否则为撤稿原因。
        删除同时释放文件关联并安排清理；撤稿只记录事实，不删除原稿和评审任务。
        """
        service = self.papers
        with service.database.transaction() as connection:
            existing = service.repository.find_owned(connection, paper_id, user_id)
            if existing is None:
                raise BusinessError('PAPER_NOT_FOUND', '论文不存在或无权访问', 404)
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
            if reason is None:
                previous = {int(value) for value in current.attachment_file_ids}
                if current.body_file_id:
                    previous.add(int(current.body_file_id))
                service.files.prepare_paper_files(connection, user_id, None, [], paper_id, previous)
            service.repository.close_paper(connection, paper_id, reason)

    def check_due(self, user_id: int | None = None) -> int:
        """检查已截止会议，返回本次判定数量；重复执行只处理pending论文。

        后台不传user_id以检查全部会议，页面刷新传当前账号以缩小会议范围。
        每会议独立事务，锁定后重读截止时间，与保存和延期使用相同锁顺序。
        """
        service = self.papers
        with service.database.transaction() as connection:
            conferences = service.repository.due_conferences(connection, user_id)
        checked = 0
        for conference_id in conferences:
            with service.database.transaction() as connection:
                conference = service.conferences.get_timeline(connection, conference_id, for_update=True)
                if conference is None or conference.paper_due_at is None or service.database.now(connection) < conference.paper_due_at:
                    continue
                checked += self.check_pending(connection, conference_id)
        return checked

    def check_pending(self, connection: DatabaseConnection, conference_id: int) -> int:
        """在调用方事务内补查资格；调用方已锁定会议并确认正文截止。"""
        pending = self.papers.repository.pending_papers(connection, conference_id)
        for paper_id, submitter_id in pending:
            detail = self.papers.repository.find_owned(connection, paper_id, submitter_id)
            assert detail is not None
            self.papers.repository.save_eligibility(connection, paper_id, self.is_complete(connection, detail, submitter_id))
        return len(pending)

    def is_complete(self, connection: DatabaseConnection, detail: PaperDetail, submitter_id: int) -> bool:
        """根据已保存原稿检查必填信息、本人署名和PDF，不检查用户后来修改的个人资料。

        connection与截止判定共用事务；detail为锁定稿件，submitter_id来自数据库。
        复用投稿模型检查作者、单位和关键词，正文实际文件必须仍可读取。
        """
        if detail.withdrawn_at or detail.exited_at or not detail.body_file_id:
            return False
        try:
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
            record = self.papers.files.repository.find(connection, int(detail.body_file_id))
            if record is None:
                return False
            with self.papers.files.storage.path(record.storage_key).open('rb') as stream:
                content = stream.read(BODY_MAX_BYTES + 1)
            self.papers.files.documents.validate(record.original_name, content, 'body')
            return True
        except (ValidationError, BusinessError, OSError, ValueError):
            return False
