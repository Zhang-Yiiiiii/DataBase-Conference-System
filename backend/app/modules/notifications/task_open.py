"""提供站内消息与业务邮件的评审任务开放通知。"""

from datetime import datetime, timedelta
from typing import TypedDict, cast

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.core.database import Database
from app.modules.notifications.mail_service import NotificationService


class OpenTask(TypedDict):
    """待通知审稿人的已开放评审任务摘要。

    Attributes:
        id: 记录的唯一编号。
        conference_id: 目标会议的编号。
        reviewer_id: 负责评审的用户账号编号。
        email: 用户邮箱地址。
        name: 展示在页面上的名称。
        paper_number: 分配给论文并对用户展示的编号。
        due_at: 当前操作适用的截止时间。
    """

    id: int
    conference_id: int
    reviewer_id: int
    email: str
    name: str
    paper_number: str
    due_at: datetime


class TaskOpenRepository:
    """访问站内消息与业务邮件所需的数据库记录。"""
    def conferences(self, connection: DatabaseConnection) -> list[int]:
        """找出已到评审开始时间、且存在已发布评审任务的会议编号列表。

        Args:
            connection: 调用方当前的数据库连接。

        Returns:
            当前存在尚需通知的开放评审任务的会议编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                '''
                SELECT DISTINCT c.id
                FROM conferences c
                JOIN review_tasks t ON t.conference_id = c.id
                WHERE c.review_starts_at <= clock_timestamp()
                  AND t.published_at <= clock_timestamp()
                ORDER BY c.id
                '''
            )
            return [row[0] for row in cursor.fetchall()]

    def pending(self, connection: DatabaseConnection, conference_id: int) -> list[OpenTask]:
        """查询已开放且尚未发送开放通知的审稿任务。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。

        Returns:
            会议内已经向审稿人开放且尚未生成通知的评审任务。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 锁会议行，与发布分配方案、论文撤稿保持一致的加锁顺序
            cursor.execute('SELECT id FROM conferences WHERE id = %s FOR UPDATE', (conference_id,))

            cursor.execute(
                """
                SELECT t.id,
                       t.conference_id,
                       t.reviewer_id,
                       u.email,
                       c.name,
                       p.paper_number,
                       COALESCE(t.initial_review_due_at, c.initial_review_due_at) AS due_at
                FROM review_tasks t
                JOIN conferences c ON c.id = t.conference_id
                JOIN papers p ON p.id = t.paper_id
                JOIN users u ON u.id = t.reviewer_id
                WHERE c.id = %s
                  AND c.review_starts_at <= clock_timestamp()
                  AND t.published_at <= clock_timestamp()
                  AND p.deleted_at IS NULL
                  AND p.withdrawn_at IS NULL
                  AND p.exited_at IS NULL
                  AND NOT EXISTS (
                      SELECT 1
                      FROM notifications n
                      WHERE n.recipient_id = t.reviewer_id
                        AND n.event_key = 'task-open:' || t.id::text
                  )
                ORDER BY t.id
                """,
                (conference_id,),
            )
            return cast(list[OpenTask], cursor.fetchall())

    def create_message(self, connection: DatabaseConnection, task: OpenTask, content: str) -> int:
        """为审稿人记录指定任务的开放通知并返回编号。

        Args:
            connection: 调用方当前的数据库连接。
            task: 与本次操作有关的审稿任务资料。
            content: 用于存储或展示的当前内容。

        Returns:
            所创建记录的内部编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO notifications(conference_id, recipient_id, event_key, message_type, title, content, task_id)
                VALUES (%s, %s, %s, 'task_open', '评审任务已开放', %s, %s)
                RETURNING id
                """,
                (task['conference_id'], task['reviewer_id'], f"task-open:{task['id']}", content, task['id']),
            )
            row = cursor.fetchone()
            assert row is not None
            return cast(int, row[0])


class TaskOpenService:
    """处理站内消息与业务邮件的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        notifications: 记录站内通知并生成业务邮件任务的服务。
    """
    def __init__(self, database: Database, repository: TaskOpenRepository, notifications: NotificationService) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
            notifications: 记录站内通知并生成业务邮件任务的服务。
        """
        self.database = database
        self.repository = repository
        self.notifications = notifications

    def check_due(self) -> int:
        """后台定时扫描入口：为已开放评审任务生成站内信并同事务入队邮件任务。

        不直接连接 SMTP，由独立发信进程异步投递；重复扫描靠 event_key 保证幂等。

        Returns:
            本次操作统计或处理的记录数量。
        """
        # 1. 先找出所有可能存在未通知任务的会议
        with self.database.transaction() as connection:
            conferences = self.repository.conferences(connection)

        # 2. 按会议粒度开短事务并加会议锁，逐条生成站内信并入队邮件
        count = 0
        for conference_id in conferences:
            with self.database.transaction() as connection:
                for task in self.repository.pending(connection, conference_id):
                    content = (
                        f"您在“{task['name']}”的论文 {task['paper_number']} 评审任务已开放。\n"
                        f"初审截止时间（UTC）：{task['due_at'].isoformat()}。\n"
                        '请登录会议系统，在“我的评审任务”中查看论文。'
                    )
                    message_id = self.repository.create_message(connection, task, content)
                    self.notifications.enqueue_task_open(
                        connection,
                        task['id'],
                        message_id,
                        task['email'],
                        content,
                        self.database.now(connection) + timedelta(days=7),
                    )
                    count += 1

        return count
