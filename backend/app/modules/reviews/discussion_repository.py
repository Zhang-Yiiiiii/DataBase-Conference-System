from datetime import datetime
from typing import cast

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.reviews.discussion_schemas import (
    DiscussionPaper,
    ReplyItem,
    SharedReview,
)
from app.modules.reviews.initial_repository import InitialReviewRepository
from app.modules.reviews.initial_schemas import InitialReviewForm


class DiscussionRepository:
    def paper(
        self,
        connection: DatabaseConnection,
        paper_id: int,
    ) -> DiscussionPaper | None:
        """按会议、论文顺序加锁，读取有效回复期限和论文状态。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 1. 定位论文所属会议
            cursor.execute(
                'SELECT conference_id FROM papers WHERE id = %s',
                (paper_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None

            # 2. 按 会议 -> 论文 顺序加行锁，与改期及撤稿事务保持一致
            cursor.execute(
                'SELECT id FROM conferences WHERE id = %s FOR UPDATE',
                (row['conference_id'],),
            )
            cursor.execute(
                'SELECT id FROM papers WHERE id = %s FOR UPDATE',
                (paper_id,),
            )

            # 3. 读取有效回复窗口、目标评审数与论文停止标记
            cursor.execute(
                """
                SELECT
                    p.id,
                    p.conference_id,
                    p.submitter_id,
                    p.paper_number,
                    u.email,
                    c.rebuttal_starts_at AS starts_at,
                    COALESCE(p.special_rebuttal_due_at, c.rebuttal_due_at) AS due_at,
                    c.target_review_count AS target_count,
                    (
                        p.deleted_at IS NOT NULL
                        OR p.withdrawn_at IS NOT NULL
                        OR p.exited_at IS NOT NULL
                    ) AS stopped
                FROM papers p
                JOIN conferences c ON c.id = p.conference_id
                JOIN users u ON u.id = p.submitter_id
                WHERE p.id = %s
                """,
                (paper_id,),
            )
            return DiscussionPaper.model_validate(cursor.fetchone())

    def task_owner(
        self,
        connection: DatabaseConnection,
        task_id: int,
    ) -> tuple[int, int] | None:
        """返回任务所属论文和审稿账号，供服务检查身份，内部编号不返回前端。"""
        with connection.cursor() as cursor:
            cursor.execute(
                'SELECT paper_id, reviewer_id FROM review_tasks WHERE id = %s',
                (task_id,),
            )
            return cast(tuple[int, int] | None, cursor.fetchone())

    def is_admin(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        user_id: int,
    ) -> bool:
        """检查本会议管理员身份，平台管理员不自动取得论文权限。"""
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 1
                FROM conference_admins
                WHERE conference_id = %s AND user_id = %s
                """,
                (conference_id, user_id),
            )
            return cursor.fetchone() is not None

    def reviews(
        self,
        connection: DatabaseConnection,
        paper_id: int,
        published_only: bool,
    ) -> list[SharedReview]:
        """读取已提交初审，作者入口只取已发布内容，草稿始终不返回。"""
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT t.id, t.anonymous_code
                FROM review_tasks t
                JOIN initial_reviews r ON r.task_id = t.id
                WHERE t.paper_id = %s
                  AND t.published_at IS NOT NULL
                  AND r.submitted_at IS NOT NULL
                  AND (%s = FALSE OR r.published_at IS NOT NULL)
                ORDER BY t.id
                """,
                (paper_id, published_only),
            )
            tasks = cursor.fetchall()

        # 逐条组装匿名初审详情
        result: list[SharedReview] = []
        for task_id, code in tasks:
            record = InitialReviewRepository().find(connection, task_id)
            assert record is not None and record.submitted_at is not None

            form = InitialReviewForm.model_validate(
                {field: getattr(record, field) for field in InitialReviewForm.model_fields}
            )
            result.append(
                SharedReview(
                    task_id=str(task_id),
                    anonymous_code=code,
                    form=form,
                    submitted_at=record.submitted_at,
                    published_at=record.published_at,
                )
            )
        return result

    def task_count(self, connection: DatabaseConnection, paper_id: int) -> int:
        """统计已发布任务数，用于展示应收意见数量。"""
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT count(*)
                FROM review_tasks
                WHERE paper_id = %s AND published_at IS NOT NULL
                """,
                (paper_id,),
            )
            row = cursor.fetchone()
            assert row is not None
            return int(row[0])

    def replies(
        self,
        connection: DatabaseConnection,
        task_id: int,
        submitter_id: int,
        page: int,
        page_size: int,
    ) -> tuple[list[ReplyItem], int]:
        """按发表顺序分页，响应只含作者/审稿人身份，不包含真实账号。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 统计讨论消息总数
            cursor.execute(
                'SELECT count(*) AS total FROM review_replies WHERE task_id = %s',
                (task_id,),
            )
            row = cursor.fetchone()
            assert row is not None
            total = row['total']

            # 按发表顺序分页读取，并将发送人匿名化为 author / reviewer
            offset = (page - 1) * page_size
            cursor.execute(
                """
                SELECT
                    id::text,
                    content,
                    created_at,
                    CASE
                        WHEN sender_id = %s THEN 'author'
                        ELSE 'reviewer'
                    END AS role
                FROM review_replies
                WHERE task_id = %s
                ORDER BY id
                LIMIT %s OFFSET %s
                """,
                (submitter_id, task_id, page_size, offset),
            )
            items = [ReplyItem.model_validate(item) for item in cursor.fetchall()]
            return items, total

    def add_reply(
        self,
        connection: DatabaseConnection,
        task_id: int,
        user_id: int,
        content: str,
        now: datetime,
    ) -> None:
        """新增回复，不提供修改和删除操作。"""
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO review_replies (task_id, sender_id, content, created_at)
                VALUES (%s, %s, %s, %s)
                """,
                (task_id, user_id, content, now),
            )
