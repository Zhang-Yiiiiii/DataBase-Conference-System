"""提供论文评审的数据库查询及写入。"""

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.reviews.task_schemas import (
    ReviewFile,
    ReviewKeyword,
    ReviewPaper,
    ReviewTaskItem,
    ReviewTaskPage,
)


# 列表和详情共用同一开放条件，未发布或未到评审开始时间的任务不返回给审稿人。
TASK_QUERY = """
    SELECT
        t.id::text,
        c.id::text AS conference_id,
        c.name AS conference_name,
        p.paper_number,
        p.title_zh,
        p.title_en,
        t.anonymous_code,
        COALESCE(t.initial_review_due_at, c.initial_review_due_at) AS due_at,
        CASE
            WHEN r.submitted_at IS NOT NULL THEN 'submitted'
            WHEN r.task_id IS NOT NULL THEN 'draft'
            ELSE 'not_started'
        END AS review_status,
        (rr.task_id IS NOT NULL) AS reassessment_submitted,
        (
            p.deleted_at IS NOT NULL
            OR p.withdrawn_at IS NOT NULL
            OR p.exited_at IS NOT NULL
        ) AS stopped
    FROM review_tasks t
    JOIN conferences c ON c.id = t.conference_id
    JOIN papers p ON p.id = t.paper_id
    LEFT JOIN initial_reviews r ON r.task_id = t.id
    LEFT JOIN review_reassessments rr ON rr.task_id = t.id
    WHERE t.reviewer_id = %s
      AND t.published_at <= clock_timestamp()
      AND c.review_starts_at <= clock_timestamp()
"""


class ReviewTaskRepository:
    """访问论文评审所需的数据库记录。"""
    def list_tasks(
        self,
        connection: DatabaseConnection,
        user_id: int,
        page: int,
        page_size: int,
    ) -> ReviewTaskPage:
        """分页读取当前用户已开放的任务，停止的任务保留在列表中。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
            page: 从 1 开始的页码。
            page_size: 每页最多返回的记录数。

        Returns:
            当前页记录、匹配总数和分页信息。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 统计已开放任务总数
            cursor.execute(
                'SELECT count(*) AS total FROM (' + TASK_QUERY + ') opened',
                (user_id,),
            )
            count = cursor.fetchone()
            assert count is not None

            # 按任务编号倒序分页读取当前页数据
            offset = (page - 1) * page_size
            cursor.execute(
                TASK_QUERY + ' ORDER BY t.id DESC LIMIT %s OFFSET %s',
                (user_id, page_size, offset),
            )
            items = [ReviewTaskItem.model_validate(row) for row in cursor.fetchall()]

            return ReviewTaskPage(
                items=items,
                total=count['total'],
                page=page,
                page_size=page_size,
            )

    def paper(
        self,
        connection: DatabaseConnection,
        user_id: int,
        task_id: int,
    ) -> ReviewPaper | None:
        """查询审稿人已开放任务所对应的匿名论文资料。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
            task_id: 目标审稿任务的编号。

        Returns:
            任务对应的匿名稿件和文件信息。任务不属于本人、未开放或已停止时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 1. 校验任务归属、开放条件及论文是否已停止
            cursor.execute(TASK_QUERY + ' AND t.id = %s', (user_id, task_id))
            row = cursor.fetchone()
            if row is None or row['stopped']:
                return None
            task = ReviewTaskItem.model_validate(row)

            # 2. 读取论文匿名正文信息与摘要
            cursor.execute(
                """
                SELECT
                    p.id,
                    p.paper_type,
                    p.abstract_zh,
                    p.abstract_en,
                    p.body_file_id
                FROM papers p
                JOIN review_tasks t ON t.paper_id = p.id
                WHERE t.id = %s
                """,
                (task_id,),
            )
            paper = cursor.fetchone()
            assert paper is not None

            # 3. 读取论文关键词列表
            cursor.execute(
                """
                SELECT keyword_zh, keyword_en
                FROM paper_keywords
                WHERE paper_id = %s
                ORDER BY keyword_en
                """,
                (paper['id'],),
            )
            keywords = [ReviewKeyword.model_validate(item) for item in cursor.fetchall()]

            # 4. 读取正文文件元数据（缺少正文文件时视为不可查看）
            cursor.execute(
                """
                SELECT id::text, file_type, size_bytes
                FROM files
                WHERE id = %s
                """,
                (paper['body_file_id'],),
            )
            body = cursor.fetchone()
            if body is None:
                return None

            # 5. 读取补充附件并统一生成匿名下载文件名
            cursor.execute(
                """
                SELECT f.id::text, f.file_type, f.size_bytes
                FROM files f
                JOIN paper_attachments a ON a.file_id = f.id
                WHERE a.paper_id = %s
                ORDER BY f.id
                """,
                (paper['id'],),
            )
            attachments = [
                ReviewFile(**item, name=f"supplement-{index}.{item['file_type']}")
                for index, item in enumerate(cursor.fetchall(), 1)
            ]

            return ReviewPaper(
                task=task,
                paper_type=paper['paper_type'],
                abstract_zh=paper['abstract_zh'],
                abstract_en=paper['abstract_en'],
                keywords=keywords,
                body=ReviewFile(**body, name=f'{task.paper_number}.pdf'),
                attachments=attachments,
            )
