"""提供应用配置与数据库访问的连接与事务管理。"""

from collections.abc import Callable, Iterator
from psycopg2.extensions import connection as DatabaseConnection
import json
from contextlib import contextmanager
from datetime import datetime

import psycopg2
from psycopg2 import sql

from app.core.config import Settings


class TransactionConnection(DatabaseConnection):
    """保存当前事务成功提交后才执行的操作。"""

    def __init__(self, dsn: str) -> None:
        super().__init__(dsn)
        self.after_commit: list[Callable[[], None]] = []


class Database:
    """提供会议系统访问数据库和管理事务的入口。

    Attributes:
        settings: 实例使用的配置，传入后应用按其设置初始化。
    """
    def __init__(self, settings: Settings) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            settings: 实例使用的配置，传入后应用按其设置初始化。
        """
        self.settings = settings

    @staticmethod
    def now(connection: DatabaseConnection) -> datetime:
        """读取数据库当前时间，使阶段判断与数据库截止查询使用同一时钟。

        Args:
            connection: 调用方当前的数据库连接。

        Returns:
            当前事务中获取的数据库时钟时间。
        """
        with connection.cursor() as cursor:
            cursor.execute('SELECT clock_timestamp()')
            row = cursor.fetchone()
            assert row is not None
            value: datetime = row[0]
            return value

    @contextmanager
    def transaction(self) -> Iterator[DatabaseConnection]:
        """打开一次数据库事务，供服务层和仓储共用。

        with 块中取得数据库连接，正常结束时提交，发生异常时回滚。离开 with 块后关闭连接。

        Returns:
            一个事务上下文。进入时取得数据库连接，正常退出提交，异常退出回滚。
        """
        config = json.loads(self.settings.database_config.read_text(encoding="utf-8-sig"))
        config["connect_timeout"] = 5
        connection = psycopg2.connect(connection_factory=TransactionConnection, **config)
        assert isinstance(connection, TransactionConnection)
        try:
            with connection:
                with connection.cursor() as cursor:
                    cursor.execute(
                        sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(
                            sql.Identifier(self.settings.database_schema)
                        )
                    )
                    cursor.execute("SET LOCAL TIME ZONE 'UTC'")
                    cursor.execute("SET LOCAL statement_timeout = 5000")
                yield connection
        finally:
            connection.close()
        # 回滚或提交失败时不会执行这里的发信操作
        for callback in connection.after_commit:
            callback()
