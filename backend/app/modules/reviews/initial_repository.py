"""定义论文初审的数据库查询及写入。"""

from datetime import datetime

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.reviews.initial_schemas import (
    InitialReviewContext,
    InitialReviewForm,
    InitialReviewRecord,
)


class InitialReviewRepository:
    """访问论文评审所需的数据库记录。"""
    def context(
        self,
        connection: DatabaseConnection,
        task_id: int,
        user_id: int,
    ) -> InitialReviewContext | None:
        """读取本人任务，并按会议、论文、任务顺序加锁。

        Args:
            connection: 调用方当前的数据库连接。
            task_id: 目标审稿任务的编号。
            user_id: 目标用户账号的编号。

        Returns:
            本人评审任务和相关会议及论文状态。找不到匹配任务时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 1. 定位任务关联的会议与论文，非本人任务直接返回
            cursor.execute(
                """
                SELECT conference_id, paper_id
                FROM review_tasks
                WHERE id = %s AND reviewer_id = %s
                """,
                (task_id, user_id),
            )
            row = cursor.fetchone()
            if row is None:
                return None

            # 2. 按 会议 -> 论文 -> 任务 固定顺序加行锁，防止与撤稿/改期产生死锁
            cursor.execute(
                'SELECT id FROM conferences WHERE id = %s FOR UPDATE',
                (row['conference_id'],),
            )
            cursor.execute(
                'SELECT id FROM papers WHERE id = %s FOR UPDATE',
                (row['paper_id'],),
            )
            cursor.execute(
                'SELECT id FROM review_tasks WHERE id = %s FOR UPDATE',
                (task_id,),
            )

            # 3. 加锁后重读最新的开放时间、有效截止时间及停止状态
            cursor.execute(
                """
                SELECT
                    t.id AS task_id,
                    t.conference_id,
                    t.paper_id,
                    t.reviewer_id,
                    t.published_at AS task_published_at,
                    c.review_starts_at AS starts_at,
                    COALESCE(t.initial_review_due_at, c.initial_review_due_at) AS due_at,
                    (
                        p.deleted_at IS NOT NULL
                        OR p.withdrawn_at IS NOT NULL
                        OR p.exited_at IS NOT NULL
                    ) AS stopped
                FROM review_tasks t
                JOIN conferences c ON c.id = t.conference_id
                JOIN papers p ON p.id = t.paper_id
                WHERE t.id = %s AND t.reviewer_id = %s
                """,
                (task_id, user_id),
            )
            result = cursor.fetchone()
            return InitialReviewContext.model_validate(result) if result else None

    def find(
        self,
        connection: DatabaseConnection,
        task_id: int,
    ) -> InitialReviewRecord | None:
        """查询指定审稿任务已保存或已经提交的初审记录。

        Args:
            connection: 调用方当前的数据库连接。
            task_id: 目标审稿任务的编号。

        Returns:
            该任务保存过的初审表及提交状态。没有记录时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                'SELECT * FROM initial_reviews WHERE task_id = %s',
                (task_id,),
            )
            row = cursor.fetchone()
            return InitialReviewRecord.model_validate(row) if row else None

    def save(
        self,
        connection: DatabaseConnection,
        task_id: int,
        form: InitialReviewForm,
        submitted_at: datetime | None,
        now: datetime,
        exists: bool,
    ) -> None:
        """保存整份表单，调用方已锁任务并检查版本；保留首次提交时间。

        Args:
            connection: 调用方当前的数据库连接。
            task_id: 目标审稿任务的编号。
            form: 本次新增或更新所使用的业务表单。
            submitted_at: 业务表单正式提交的时间。
            now: 判定业务窗口所使用的当前时间。
            exists: 是否已存在匹配的业务记录。
        """
        fields = list(InitialReviewForm.model_fields)
        values = [getattr(form, field) for field in fields]

        with connection.cursor() as cursor:
            if exists:
                # 已有记录：整表覆盖，并保证 updated_at 严格递增以刷新 ETag
                assignments = ', '.join(f'{field} = %s' for field in fields)
                cursor.execute(
                    f"""
                    UPDATE initial_reviews
                    SET {assignments},
                        submitted_at = %s,
                        updated_at = GREATEST(%s, updated_at + INTERVAL '1 microsecond')
                    WHERE task_id = %s
                    """,
                    (*values, submitted_at, now, task_id),
                )
            else:
                # 首次保存：插入该任务对应的初审行
                columns = ', '.join(fields)
                placeholders = ', '.join(['%s'] * len(fields))
                cursor.execute(
                    f"""
                    INSERT INTO initial_reviews (task_id, {columns}, submitted_at, updated_at)
                    VALUES (%s, {placeholders}, %s, %s)
                    """,
                    (task_id, *values, submitted_at, now),
                )
