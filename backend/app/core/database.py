from collections.abc import Iterator
from psycopg2.extensions import connection as DatabaseConnection
import json
from contextlib import contextmanager
from datetime import datetime

import psycopg2
from psycopg2 import sql

from app.core.config import Settings


class Database:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @staticmethod
    def now(connection: DatabaseConnection) -> datetime:
        """读取数据库当前时间，使阶段判断与数据库截止查询使用同一时钟。"""
        with connection.cursor() as cursor:
            cursor.execute('SELECT clock_timestamp()')
            row = cursor.fetchone()
            assert row is not None
            value: datetime = row[0]
            return value

    @contextmanager
    def transaction(self) -> Iterator[DatabaseConnection]:
        """打开一次数据库事务，供服务层和仓储共用。

        with 块中取得数据库连接，正常结束时提交，发生异常时回滚。
        离开 with 块后关闭连接。
        """
        config = json.loads(self.settings.database_config.read_text(encoding="utf-8-sig"))
        config["connect_timeout"] = 5
        connection = psycopg2.connect(**config)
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
