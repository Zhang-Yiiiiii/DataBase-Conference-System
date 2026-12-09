"""提供运行状态检查的业务操作。"""

from typing import Literal, TypedDict
import psycopg2

from app.core.database import Database


class HealthStatus(TypedDict):
    """表示应用服务和数据库连接的健康检查结果。

    Attributes:
        status: 记录所处的业务状态。
        database: 数据库连通性检查结果。
    """
    status: Literal["ok", "unavailable"]
    database: Literal["ok", "unavailable"]


class HealthService:
    """核对应用状态及 openGauss 数据库连通性。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
    """
    def __init__(self, database: Database) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
        """
        self.database = database

    def check(self) -> HealthStatus:
        """检查数据库连接和用户表是否可访问，返回服务与数据库状态。

        Returns:
            应用服务状态及数据库是否可访问的检查结果。
        """
        try:
            with self.database.transaction() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT 1 FROM users LIMIT 0")
        except (psycopg2.Error, OSError, ValueError, TypeError):
            return {"status": "unavailable", "database": "unavailable"}
        return {"status": "ok", "database": "ok"}
