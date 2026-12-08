from datetime import datetime

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor
from pydantic import BaseModel

from app.core.database import Database
from app.core.errors import BusinessError


class Message(BaseModel):
    id: str
    conference_id: str
    title: str
    content: str
    task_id: str | None
    created_at: datetime
    read_at: datetime | None


class MessagePage(BaseModel):
    items: list[Message]
    total: int
    unread_count: int
    page: int
    page_size: int


class InboxRepository:
    def list_messages(
        self,
        connection: DatabaseConnection,
        user_id: int,
        page: int,
        page_size: int,
    ) -> MessagePage:
        """读取本人的消息分页和全部未读数量。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 统计消息总数与未读数
            cursor.execute(
                '''
                SELECT
                    count(*) AS total,
                    count(CASE WHEN read_at IS NULL THEN 1 END) AS unread
                FROM notifications
                WHERE recipient_id = %s
                ''',
                (user_id,),
            )
            counts = cursor.fetchone()
            assert counts is not None

            # 按消息编号倒序读取当前页记录
            cursor.execute(
                '''
                SELECT
                    id::text,
                    conference_id::text,
                    title,
                    content,
                    task_id::text,
                    created_at,
                    read_at
                FROM notifications
                WHERE recipient_id = %s
                ORDER BY id DESC
                LIMIT %s OFFSET %s
                ''',
                (user_id, page_size, (page - 1) * page_size),
            )
            items = [Message.model_validate(row) for row in cursor.fetchall()]

            return MessagePage(
                items=items,
                total=counts['total'],
                unread_count=counts['unread'],
                page=page,
                page_size=page_size,
            )

    def mark_read(
        self,
        connection: DatabaseConnection,
        user_id: int,
        message_id: int,
    ) -> Message | None:
        """只更新本人的消息；重复操作保留第一次已读时间。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 用 GREATEST 兜底避免时钟微差导致 read_at 早于 created_at
            cursor.execute(
                '''
                UPDATE notifications
                SET read_at = COALESCE(
                    read_at,
                    GREATEST(created_at, clock_timestamp())
                )
                WHERE id = %s
                  AND recipient_id = %s
                RETURNING
                    id::text,
                    conference_id::text,
                    title,
                    content,
                    task_id::text,
                    created_at,
                    read_at
                ''',
                (message_id, user_id),
            )
            row = cursor.fetchone()
            return Message.model_validate(row) if row else None


class InboxService:
    def __init__(self, database: Database, repository: InboxRepository) -> None:
        self.database = database
        self.repository = repository

    def list_messages(self, user_id: int, page: int, page_size: int) -> MessagePage:
        """按会话用户读取站内消息。"""
        with self.database.transaction() as connection:
            return self.repository.list_messages(connection, user_id, page, page_size)

    def mark_read(self, user_id: int, message_id: int) -> Message:
        """标记本人消息已读，其他人的消息按不存在处理。"""
        with self.database.transaction() as connection:
            message = self.repository.mark_read(connection, user_id, message_id)
            if message is None:
                raise BusinessError('MESSAGE_NOT_FOUND', '消息不存在', 404)
            return message
