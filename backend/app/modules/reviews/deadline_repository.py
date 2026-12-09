"""定义论文例外期限与审稿补交的数据库查询及写入。"""

from datetime import datetime

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.reviews.deadline_schemas import (
    DeadlineTask,
    EffectiveDeadlines,
    PaperDeadlineState,
    PaperDeadlineUpdate,
)

# 字段名固定来自程序常量，SQL 参数值统一通过参数绑定传入。
DEADLINE_FIELDS = (
    'rebuttal_due_at',
    'reassessment_due_at',
    'decision_publish_at',
    'final_due_at',
)


class PaperDeadlineRepository:
    """访问论文评审所需的数据库记录。"""
    def task_paper(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        task_id: int,
    ) -> int | None:
        """查找本会议任务所属论文，后续统一走论文锁和管理员校验。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            task_id: 目标审稿任务的编号。

        Returns:
            满足条件的业务记录或处理结果，无法取得时返回 None。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT paper_id
                FROM review_tasks
                WHERE id = %s AND conference_id = %s
                """,
                (task_id, conference_id),
            )
            row = cursor.fetchone()
            return int(row[0]) if row else None

    def load(
        self,
        connection: DatabaseConnection,
        conference_id: int,
        paper_id: int,
        user_id: int,
    ) -> PaperDeadlineState | None:
        """查询论文的有效期限和各审稿任务的提交状态。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。
            paper_id: 目标论文的编号。
            user_id: 目标用户账号的编号。

        Returns:
            可管理论文的期限快照及审稿提交状态。无可管理的匹配论文时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 1. 校验本会议管理员权限并锁定会议行
            cursor.execute(
                """
                SELECT id
                FROM conferences
                WHERE id = %s
                  AND EXISTS (
                      SELECT 1
                      FROM conference_admins
                      WHERE conference_id = %s AND user_id = %s
                  )
                FOR UPDATE
                """,
                (conference_id, conference_id, user_id),
            )
            if cursor.fetchone() is None:
                return None

            # 2. 锁定目标论文行及该论文下全部评审任务行（按 ID 排序防死锁）
            cursor.execute(
                """
                SELECT id
                FROM papers
                WHERE id = %s AND conference_id = %s
                FOR UPDATE
                """,
                (paper_id, conference_id),
            )
            if cursor.fetchone() is None:
                return None

            cursor.execute(
                """
                SELECT id
                FROM review_tasks
                WHERE paper_id = %s
                ORDER BY id
                FOR UPDATE
                """,
                (paper_id,),
            )
            cursor.fetchall()

            # 3. 读取会议默认期限、论文例外期限及终审发布状态
            columns = ', '.join(
                f'c.{field}, p.special_{field}' for field in DEADLINE_FIELDS
            )
            cursor.execute(
                f"""
                SELECT
                    p.id::text AS paper_id,
                    p.conference_id::text,
                    p.paper_number,
                    (
                        p.deleted_at IS NOT NULL
                        OR p.withdrawn_at IS NOT NULL
                        OR p.exited_at IS NOT NULL
                    ) AS stopped,
                    d.published_at AS decision_published_at,
                    c.review_starts_at,
                    c.initial_review_due_at,
                    c.rebuttal_starts_at,
                    {columns}
                FROM papers p
                JOIN conferences c ON c.id = p.conference_id
                LEFT JOIN paper_decisions d ON d.paper_id = p.id
                WHERE p.id = %s
                """,
                (paper_id,),
            )
            row = cursor.fetchone()
            assert row is not None

            # 组装默认期限、单篇覆盖值与实际生效期限
            defaults = EffectiveDeadlines.model_validate(
                {field: row[field] for field in DEADLINE_FIELDS}
            )
            overrides = PaperDeadlineUpdate.model_validate(
                {f'special_{field}': row[f'special_{field}'] for field in DEADLINE_FIELDS}
            )
            effective = EffectiveDeadlines.model_validate(
                {field: row[f'special_{field}'] or row[field] for field in DEADLINE_FIELDS}
            )

            # 4. 读取该论文下各评审任务的补交期限及初审提交状态
            cursor.execute(
                """
                SELECT
                    t.id::text,
                    t.anonymous_code,
                    u.name AS reviewer_name,
                    t.initial_review_due_at,
                    COALESCE(t.initial_review_due_at, %s) AS effective_due_at,
                    t.published_at,
                    r.submitted_at,
                    r.published_at AS review_published_at
                FROM review_tasks t
                JOIN users u ON u.id = t.reviewer_id
                LEFT JOIN initial_reviews r ON r.task_id = t.id
                WHERE t.paper_id = %s
                ORDER BY t.id
                """,
                (row['initial_review_due_at'], paper_id),
            )
            tasks = [DeadlineTask.model_validate(task) for task in cursor.fetchall()]

            return PaperDeadlineState(
                paper_id=row['paper_id'],
                conference_id=row['conference_id'],
                paper_number=row['paper_number'],
                stopped=row['stopped'],
                decision_published_at=row['decision_published_at'],
                review_starts_at=row['review_starts_at'],
                initial_review_due_at=row['initial_review_due_at'],
                rebuttal_starts_at=row['rebuttal_starts_at'],
                defaults=defaults,
                overrides=overrides,
                effective=effective,
                tasks=tasks,
            )

    def save_paper(
        self,
        connection: DatabaseConnection,
        paper_id: int,
        data: PaperDeadlineUpdate,
    ) -> None:
        """保存单篇例外时间，不修改会议默认值或已有评审意见。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。
            data: 此次请求中待校验并处理的业务表单。
        """
        assignments = ', '.join(f'special_{field} = %s' for field in DEADLINE_FIELDS)
        values = [getattr(data, f'special_{field}') for field in DEADLINE_FIELDS]

        with connection.cursor() as cursor:
            cursor.execute(
                f"""
                UPDATE papers
                SET {assignments},
                    updated_at = GREATEST(
                        clock_timestamp(),
                        updated_at + INTERVAL '1 microsecond'
                    )
                WHERE id = %s
                """,
                (*values, paper_id),
            )

    def save_extension(
        self,
        connection: DatabaseConnection,
        task_id: int,
        due_at: datetime,
    ) -> None:
        """只更新原任务的补交期限，保留审稿人和任务编号。

        Args:
            connection: 调用方当前的数据库连接。
            task_id: 目标审稿任务的编号。
            due_at: 当前操作适用的截止时间。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE review_tasks
                SET initial_review_due_at = %s
                WHERE id = %s
                """,
                (due_at, task_id),
            )
