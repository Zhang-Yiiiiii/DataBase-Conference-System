"""提供论文定稿的数据库查询及写入。"""

from datetime import datetime

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.modules.finals.schemas import (
    FinalCheck,
    FinalCheckInput,
    FinalRecord,
    FinalSubmit,
)
from app.modules.reviews.discussion_schemas import DiscussionPaper


class FinalRepository:
    """访问论文定稿所需的数据库记录。"""
    def find(
        self,
        connection: DatabaseConnection,
        paper_id: int,
    ) -> FinalRecord | None:
        """查询论文目前提交的定稿内容、轮次和修改期限。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。

        Returns:
            已提交的定稿及其当前轮次。尚未提交时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 加行锁读取定稿主记录，避免提交与检查并发修改
            cursor.execute(
                """
                SELECT title_zh,
                       title_en,
                       abstract_zh,
                       abstract_en,
                       body_file_id::text,
                       content_version,
                       submitted_at,
                       updated_at,
                       special_revision_due_at
                FROM final_submissions
                WHERE paper_id = %s
                FOR UPDATE
                """,
                (paper_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None

            # 按文件编号排序加载当前定稿的补充附件列表
            cursor.execute(
                """
                SELECT file_id::text
                FROM final_attachments
                WHERE paper_id = %s
                ORDER BY file_id
                """,
                (paper_id,),
            )
            return FinalRecord.model_validate(
                {
                    **row,
                    'attachment_file_ids': [
                        item['file_id'] for item in cursor.fetchall()
                    ],
                }
            )

    def checks(
        self,
        connection: DatabaseConnection,
        paper_id: int,
    ) -> list[FinalCheck]:
        """按提交轮次倒序返回检查记录，管理员与作者读取同一份历史。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。

        Returns:
            定稿检查历史，按提交轮次倒序排列。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT id::text,
                       checked_version,
                       result,
                       comment,
                       checked_at
                FROM final_checks
                WHERE paper_id = %s
                ORDER BY checked_version DESC, id DESC
                """,
                (paper_id,),
            )
            return [FinalCheck.model_validate(row) for row in cursor.fetchall()]

    def save(
        self,
        connection: DatabaseConnection,
        paper_id: int,
        form: FinalSubmit,
        now: datetime,
    ) -> None:
        """正式提交当前内容，首次建记录，退回后重交递增轮次并进入待检查。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。
            form: 本次新增或更新所使用的业务表单。
            now: 判定业务窗口所使用的当前时间。
        """
        values = (
            form.title_zh,
            form.title_en,
            form.abstract_zh,
            form.abstract_en,
            int(form.body_file_id),
        )
        with connection.cursor() as cursor:
            if form.expected_version == 0:
                # 首次提交：新建定稿主记录
                cursor.execute(
                    """
                    INSERT INTO final_submissions (
                        title_zh,
                        title_en,
                        abstract_zh,
                        abstract_en,
                        body_file_id,
                        paper_id,
                        submitted_at,
                        updated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (*values, paper_id, now, now),
                )
            else:
                # 退回重交：递增轮次号，并保证 updated_at 严格递增
                cursor.execute(
                    """
                    UPDATE final_submissions
                    SET title_zh = %s,
                        title_en = %s,
                        abstract_zh = %s,
                        abstract_en = %s,
                        body_file_id = %s,
                        content_version = content_version + 1,
                        updated_at = GREATEST(%s, updated_at + INTERVAL '1 microsecond')
                    WHERE paper_id = %s
                    """,
                    (*values, now, paper_id),
                )

            # 重建当前定稿的附件关联
            cursor.execute(
                """
                DELETE FROM final_attachments
                WHERE paper_id = %s
                """,
                (paper_id,),
            )
            for file_id in form.attachment_file_ids:
                cursor.execute(
                    """
                    INSERT INTO final_attachments (paper_id, file_id)
                    VALUES (%s, %s)
                    """,
                    (paper_id, int(file_id)),
                )

    def add_check(
        self,
        connection: DatabaseConnection,
        paper_id: int,
        user_id: int,
        form: FinalCheckInput,
        now: datetime,
    ) -> int:
        """保存当前轮次检查并设置本次退回期限，返回检查编号供通知去重。

        Args:
            connection: 调用方当前的数据库连接。
            paper_id: 目标论文的编号。
            user_id: 目标用户账号的编号。
            form: 本次新增或更新所使用的业务表单。
            now: 判定业务窗口所使用的当前时间。

        Returns:
            新增的定稿检查记录编号，可用于关联退回通知。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO final_checks (
                    paper_id,
                    checked_version,
                    result,
                    comment,
                    checked_by,
                    checked_at
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    paper_id,
                    form.expected_version,
                    form.result,
                    form.comment,
                    user_id,
                    now,
                ),
            )
            row = cursor.fetchone()
            assert row is not None

            # 同步更新单篇例外修改期限（通过时为 None）
            cursor.execute(
                """
                UPDATE final_submissions
                SET special_revision_due_at = %s
                WHERE paper_id = %s
                """,
                (form.special_revision_due_at, paper_id),
            )
            return int(row[0])

    def notify_return(
        self,
        connection: DatabaseConnection,
        paper: DiscussionPaper,
        check_id: int,
    ) -> int:
        """退回产生一条站内消息，消息与检查记录一起提交。

        Args:
            connection: 调用方当前的数据库连接。
            paper: 本次处理的论文及其业务状态。
            check_id: 对应定稿退回记录的编号。

        Returns:
            新建的定稿退回站内通知编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO notifications (
                    conference_id,
                    recipient_id,
                    event_key,
                    message_type,
                    title,
                    content,
                    final_check_id
                )
                VALUES (%s, %s, %s, 'final_returned', '定稿已退回', %s, %s)
                RETURNING id
                """,
                (
                    paper.conference_id,
                    paper.submitter_id,
                    f'final-returned:{check_id}',
                    f'论文 {paper.paper_number} 的定稿需要修改，请查看退回原因及修改期限。',
                    check_id,
                ),
            )
            row = cursor.fetchone()
            assert row is not None
            return int(row[0])
