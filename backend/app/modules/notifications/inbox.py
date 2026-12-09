"""提供站内消息与业务邮件的站内消息收件箱。"""

from datetime import datetime

from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor
from pydantic import BaseModel

from app.core.database import Database
from app.core.errors import BusinessError


class Message(BaseModel):
    """表示收件箱中的站内通知及其阅读状态。

    Attributes:
        id: 记录的唯一编号。
        conference_id: 目标会议的编号。
        title: 页面列表中展示的标题。
        content: 用于存储或展示的当前内容。
        task_id: 目标审稿任务的编号。
        created_at: 该记录首次建立的时间。
        read_at: 用户首次阅读该站内消息的时间。
    """
    id: str
    conference_id: str
    title: str
    content: str
    task_id: str | None
    created_at: datetime
    read_at: datetime | None


class MessagePage(BaseModel):
    """表示消息查询的当前页与未读消息数量。

    Attributes:
        items: 当前页的业务记录。
        total: 符合查询条件的记录总数。
        unread_count: 当前用户尚未阅读的消息数量。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
    """
    items: list[Message]
    total: int
    unread_count: int
    page: int
    page_size: int


class InboxRepository:
    """访问站内消息与业务邮件所需的数据库记录。"""
    def list_messages(
        self,
        connection: DatabaseConnection,
        user_id: int,
        page: int,
        page_size: int,
    ) -> MessagePage:
        """读取本人的消息分页和全部未读数量。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
            page: 从 1 开始的页码。
            page_size: 每页最多返回的记录数。

        Returns:
            当前页记录、匹配总数和分页信息。
        """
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
        """只更新本人的消息；重复操作保留第一次已读时间。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
            message_id: 需要标记或引用的站内消息编号。

        Returns:
            标记后的站内消息，包含该消息第一次被读取的时间。
        """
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
    """处理站内消息与业务邮件的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
    """
    def __init__(self, database: Database, repository: InboxRepository) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
        """
        self.database = database
        self.repository = repository

    def list_messages(self, user_id: int, page: int, page_size: int) -> MessagePage:
        """当前登录用户分页查看本人站内消息及未读数量。

        Args:
            user_id: 目标用户账号的编号。
            page: 从 1 开始的页码。
            page_size: 每页最多返回的记录数。

        Returns:
            当前页站内消息、匹配总数及未读消息数量。
        """
        with self.database.transaction() as connection:
            return self.repository.list_messages(connection, user_id, page, page_size)

    def mark_read(self, user_id: int, message_id: int) -> Message:
        """标记本人消息已读，其他人的消息按不存在处理。

        Args:
            user_id: 目标用户账号的编号。
            message_id: 需要标记或引用的站内消息编号。

        Returns:
            标记后的站内消息，包含该消息第一次被读取的时间。

        Raises:
            BusinessError: 消息不存在。
        """
        with self.database.transaction() as connection:
            message = self.repository.mark_read(connection, user_id, message_id)
            if message is None:
                raise BusinessError('MESSAGE_NOT_FOUND', '消息不存在', 404)
            return message
