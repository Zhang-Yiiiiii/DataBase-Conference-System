"""会议管理员的论文查询，复用投稿详情和原稿文件权限。"""
from typing import Literal

from pydantic import BaseModel
from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.core.errors import BusinessError
from app.modules.papers.schemas import PaperListItem, PaperDetail
from app.modules.papers.service import PaperService
from app.modules.papers.lifecycle import PaperLifecycleService
from app.modules.reviews.discussion_repository import DiscussionRepository


PaperStatus = Literal['registered', 'ineligible', 'awaiting_assignment', 'under_review',
                      'reviews_returned', 'decision_pending', 'accepted', 'rejected',
                      'final_submitted', 'withdrawn', 'exited']


class ManagedPaperItem(PaperListItem):
    status: PaperStatus
    body_file_id: str | None


class ManagedPaperPage(BaseModel):
    items: list[ManagedPaperItem]
    total: int
    page: int
    page_size: int


# 状态由现有业务事实计算。退出优先于定稿和决定，未发布决定单独展示。
PAPER_QUERY = """WITH inventory AS (
    SELECT p.id,p.paper_number,p.conference_id,c.name AS conference_name,
        p.title_zh,p.title_en,p.paper_type,p.abstract_zh,p.created_at,p.eligibility,
        p.eligibility_checked_at,p.withdrawn_at,p.exited_at,p.body_file_id,
        COALESCE((SELECT string_agg(a.name, ', ' ORDER BY a.author_order)
            FROM paper_authors a WHERE a.paper_id=p.id),'') AS author_names,
        CASE WHEN p.exited_at IS NOT NULL THEN 'exited'
             WHEN p.withdrawn_at IS NOT NULL THEN 'withdrawn'
             WHEN f.paper_id IS NOT NULL THEN 'final_submitted'
             WHEN d.published_at IS NOT NULL AND d.decision='accept' THEN 'accepted'
             WHEN d.published_at IS NOT NULL AND d.decision='reject' THEN 'rejected'
             WHEN d.paper_id IS NOT NULL THEN 'decision_pending'
             WHEN EXISTS (SELECT 1 FROM review_tasks t JOIN initial_reviews r ON r.task_id=t.id
                 WHERE t.paper_id=p.id AND t.published_at IS NOT NULL AND r.submitted_at IS NOT NULL)
                 THEN 'reviews_returned'
             WHEN c.review_starts_at<=clock_timestamp() AND EXISTS (SELECT 1 FROM review_tasks t
                 WHERE t.paper_id=p.id AND t.published_at<=clock_timestamp()) THEN 'under_review'
             WHEN p.eligibility='ineligible' THEN 'ineligible'
             WHEN p.eligibility='eligible' THEN 'awaiting_assignment'
             ELSE 'registered' END AS status
    FROM papers p JOIN conferences c ON c.id=p.conference_id
    LEFT JOIN paper_decisions d ON d.paper_id=p.id
    LEFT JOIN final_submissions f ON f.paper_id=p.id
    WHERE p.conference_id=%s AND p.deleted_at IS NULL
) """
PAPER_FILTER = """ WHERE (%s='' OR paper_number ILIKE %s OR title_zh ILIKE %s OR title_en ILIKE %s)
    AND (%s IS NULL OR status=%s) """


class ManagedPaperRepository:
    def search(self, connection: DatabaseConnection, conference_id: int, keyword: str,
               status: PaperStatus | None, page: int, page_size: int) -> ManagedPaperPage:
        """按会议、编号/中英文标题关键词与计算状态分页查询论文总表。

        Args:
            connection: 外层事务连接。
            conference_id: 目标会议编号。
            keyword: 搜索关键词（自动转义 LIKE 通配符 % 和 _）。
            status: 可选的论文状态筛选值。
            page: 页码，从 1 开始。
            page_size: 每页返回条数。

        Returns:
            包含当前页论文列表与总数的 ManagedPaperPage。
        """
        # 转义反斜杠与 LIKE 通配符，防止用户输入 % 或 _ 触发非预期模糊匹配
        pattern = '%' + keyword.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        params = (conference_id, keyword, pattern, pattern, pattern, status, status)
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(PAPER_QUERY + 'SELECT COUNT(*) AS total FROM inventory' + PAPER_FILTER, params)
            count = cursor.fetchone()
            assert count is not None
            total = int(count['total'])
            cursor.execute(PAPER_QUERY + 'SELECT * FROM inventory' + PAPER_FILTER +
                           ' ORDER BY id DESC LIMIT %s OFFSET %s', (*params, page_size, (page - 1) * page_size))
            items = [ManagedPaperItem.model_validate({**row, 'id': str(row['id']),
                'conference_id': str(row['conference_id']),
                'body_file_id': str(row['body_file_id']) if row['body_file_id'] else None}) for row in cursor.fetchall()]
        return ManagedPaperPage(items=items, total=total, page=page, page_size=page_size)

    def submitter(self, connection: DatabaseConnection, conference_id: int, paper_id: int) -> int | None:
        """按会议限定论文后锁定原稿，返回内部提交人编号供复用详情查询。"""
        with connection.cursor() as cursor:
            cursor.execute('SELECT submitter_id FROM papers WHERE conference_id=%s AND id=%s AND deleted_at IS NULL FOR UPDATE',
                           (conference_id, paper_id))
            row = cursor.fetchone()
            return int(row[0]) if row else None


class ManagedPaperService:
    def __init__(self, papers: PaperService) -> None:
        self.papers = papers
        self.repository = ManagedPaperRepository()
        self.permissions = DiscussionRepository()

    def check_access(self, connection: DatabaseConnection, conference_id: int, admin_id: int) -> None:
        """先检查会议管理身份，再锁定会议，与投稿保存使用一致的锁顺序。"""
        if not self.permissions.is_admin(connection, conference_id, admin_id):
            raise BusinessError('CONFERENCE_NOT_FOUND', '会议不存在或无管理权限', 404)
        self.papers.conferences.get_timeline(connection, conference_id, for_update=True)

    def search(self, conference_id: int, admin_id: int, keyword: str, status: PaperStatus | None,
               page: int, page_size: int) -> ManagedPaperPage:
        """查询本会议全部有效记录；正文截止后先补查资格，列表和筛选使用相同状态。"""
        with self.papers.database.transaction() as connection:
            self.check_access(connection, conference_id, admin_id)
            conference = self.papers.conferences.get_timeline(connection, conference_id)
            assert conference is not None
            if conference.paper_due_at and self.papers.database.now(connection) >= conference.paper_due_at:
                PaperLifecycleService(self.papers).check_pending(connection, conference_id)
            return self.repository.search(connection, conference_id, keyword.strip(), status, page, page_size)

    def detail(self, conference_id: int, paper_id: int, admin_id: int) -> PaperDetail:
        """读取本会议原稿详情，管理员可查看材料但不能代作者编辑原稿。"""
        with self.papers.database.transaction() as connection:
            self.check_access(connection, conference_id, admin_id)
            submitter_id = self.repository.submitter(connection, conference_id, paper_id)
            if submitter_id is None:
                raise BusinessError('PAPER_NOT_FOUND', '论文不存在或不属于本会议', 404)
            detail = self.papers.repository.find_owned(connection, paper_id, submitter_id)
            assert detail is not None
            self.papers.fill_edit_permissions(connection, detail)
            detail.can_edit = detail.can_delete = detail.can_withdraw = False
            return detail
