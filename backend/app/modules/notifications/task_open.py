from datetime import datetime, timedelta
from typing import TypedDict, cast
from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor
from app.core.database import Database
from app.modules.notifications.service import NotificationService


class OpenTask(TypedDict):
    id: int
    conference_id: int
    reviewer_id: int
    email: str
    name: str
    paper_number: str
    due_at: datetime


class TaskOpenRepository:
    def conferences(self, connection: DatabaseConnection) -> list[int]:
        """找出有开放任务的会议，后续逐会议处理并核对通知记录。"""
        with connection.cursor() as cursor:
            cursor.execute('SELECT DISTINCT c.id FROM conferences c JOIN review_tasks t ON t.conference_id=c.id WHERE c.review_starts_at<=clock_timestamp() AND t.published_at<=clock_timestamp() ORDER BY c.id')
            return [row[0] for row in cursor.fetchall()]

    def pending(self, connection: DatabaseConnection, conference_id: int) -> list[OpenTask]:
        """锁定会议后查询尚未通知的有效任务，和发布、撤稿沿用同一锁顺序。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute('SELECT id FROM conferences WHERE id=%s FOR UPDATE', (conference_id,))
            cursor.execute("""
                SELECT t.id,t.conference_id,t.reviewer_id,u.email,c.name,p.paper_number,
                       COALESCE(t.initial_review_due_at,c.initial_review_due_at) AS due_at
                FROM review_tasks t JOIN conferences c ON c.id=t.conference_id
                JOIN papers p ON p.id=t.paper_id JOIN users u ON u.id=t.reviewer_id
                WHERE c.id=%s AND c.review_starts_at<=clock_timestamp()
                  AND t.published_at<=clock_timestamp() AND p.deleted_at IS NULL
                  AND p.withdrawn_at IS NULL AND p.exited_at IS NULL
                  AND NOT EXISTS (SELECT 1 FROM notifications n WHERE n.recipient_id=t.reviewer_id
                                  AND n.event_key='task-open:' || t.id::text)
                ORDER BY t.id
            """, (conference_id,))
            return cast(list[OpenTask], cursor.fetchall())

    def create_message(self, connection: DatabaseConnection, task: OpenTask, content: str) -> int:
        """记录任务开放事件，唯一事件键让重复检查只生成一份消息。"""
        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO notifications(conference_id,recipient_id,event_key,message_type,title,content,task_id)
                VALUES (%s,%s,%s,'task_open','评审任务已开放',%s,%s) RETURNING id
            """, (task['conference_id'],task['reviewer_id'],f"task-open:{task['id']}",content,task['id']))
            row = cursor.fetchone()
            assert row is not None
            return cast(int, row[0])


class TaskOpenService:
    def __init__(self, database: Database, repository: TaskOpenRepository, notifications: NotificationService) -> None:
        self.database = database
        self.repository = repository
        self.notifications = notifications

    def check_due(self) -> int:
        """扫描已发布且到达审稿开始时间的任务，按会议独立事务生成站内信与邮件任务。

        不直接连接 SMTP，由独立邮件进程异步发送；应用重启后重复扫描靠 event_key 去重。

        Returns:
            本轮新生成的评审任务开放通知条数。
        """
        with self.database.transaction() as connection:
            conferences = self.repository.conferences(connection)
        count = 0
        for conference_id in conferences:
            # 按会议粒度开短事务并加会议锁，站内信与邮件入队原子提交
            with self.database.transaction() as connection:
                for task in self.repository.pending(connection, conference_id):
                    content = (f"您在“{task['name']}”的论文 {task['paper_number']} 评审任务已开放。\n"
                               f"初审截止时间（UTC）：{task['due_at'].isoformat()}。\n"
                               '请登录会议系统，在“我的评审任务”中查看论文。')
                    message_id = self.repository.create_message(connection, task, content)
                    self.notifications.enqueue_task_open(connection, task['id'], message_id, task['email'],
                                                         content, self.database.now(connection) + timedelta(days=7))
                    count += 1
        return count
