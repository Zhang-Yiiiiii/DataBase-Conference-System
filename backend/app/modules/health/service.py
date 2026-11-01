from typing import Literal, TypedDict
import psycopg2

from app.core.database import Database


class HealthStatus(TypedDict):
    status: Literal["ok", "unavailable"]
    database: Literal["ok", "unavailable"]


class HealthService:
    def __init__(self, database: Database) -> None:
        self.database = database

    def check(self) -> HealthStatus:
        """检查数据库连接和用户表是否可访问，返回服务与数据库状态。"""
        try:
            with self.database.transaction() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT 1 FROM users LIMIT 0")
        except (psycopg2.Error, OSError, ValueError, TypeError):
            return {"status": "unavailable", "database": "unavailable"}
        return {"status": "ok", "database": "ok"}
