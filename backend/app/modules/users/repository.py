"""提供个人资料管理的数据库查询及写入。"""

from typing import cast
from psycopg2.extensions import connection as DatabaseConnection
from app.modules.users.types import ProfileRecord
from app.modules.users.schemas import ProfileUpdate
from psycopg2.extras import RealDictCursor
from app.modules.users.schemas import UserOption


class UserRepository:
    """访问个人资料管理所需的数据库记录。"""
    def find_verified_ids_by_emails(self, connection: DatabaseConnection, emails: list[str]) -> dict[str, int]:
        """根据署名邮箱查找可关联的已验证用户账号。

        Args:
            connection: 调用方当前的数据库连接。
            emails: 待查找关联账号的规范化署名邮箱。

        Returns:
            字典，键为已验证的邮箱地址，值为对应的账号编号。
        """
        with connection.cursor() as cursor:
            cursor.execute('SELECT email,id FROM users WHERE email=ANY(%s) AND email_verified_at IS NOT NULL', (emails,))
            return {str(row[0]): int(row[1]) for row in cursor.fetchall()}

    def find_by_id(
        self,
        connection: DatabaseConnection,
        user_id: int,
        for_update: bool = False
    ) -> ProfileRecord | None:
        """查询指定账号的基本资料和用于编辑的更新时间。

        for_update 为 True 时供调用方在当前事务内修改资料。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
            for_update: True 时保留该记录的写锁至当前事务结束。

        Returns:
            账号资料及更新时间。没有匹配账号时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            sql = """
                SELECT id, email, name, gender, education, professional_title,
                       phone, institution, department, postal_code, address,
                       homepage, biography, photo_file_id, updated_at
                FROM users WHERE id = %s
            """
            if for_update:
                sql += " FOR UPDATE"
            cursor.execute(sql, (user_id,))
            return cast(ProfileRecord | None, cursor.fetchone())

    def find_by_name(
        self,
        connection: DatabaseConnection,
        user_name: str,
    ) -> list[ProfileRecord]:
        """按完整姓名查询个人资料，返回所有同名用户，未找到返回空列表。

        Args:
            connection: 调用方当前的数据库连接。
            user_name: 需要精确匹配的完整用户姓名。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""
                SELECT id, email, name, gender, education, professional_title,
                       phone, institution, department, postal_code, address,
                       homepage, biography, photo_file_id, updated_at
                FROM users WHERE name = %s
            """, (user_name,))
            return cast(list[ProfileRecord], cursor.fetchall())

    def find_by_email(
        self,
        connection: DatabaseConnection,
        user_email: str,
        for_update: bool = False,
    ) -> ProfileRecord | None:
        """查询指定邮箱对应账号的个人资料和联系方式。

        for_update 为 True 时保留账号记录的写锁至事务结束。

        Args:
            connection: 调用方当前的数据库连接。
            user_email: 需要精确匹配的规范化账号邮箱。
            for_update: True 时保留该记录的写锁至当前事务结束。

        Returns:
            邮箱对应的账号和当前个人资料。查不到账号时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            sql = """
                SELECT id, email, name, gender, education, professional_title,
                       phone, institution, department, postal_code, address,
                       homepage, biography, photo_file_id, updated_at
                FROM users WHERE email = %s
            """
            if for_update:
                sql += " FOR UPDATE"
            cursor.execute(sql, (user_email,))
            return cast(ProfileRecord | None, cursor.fetchone())

    def search(
        self,
        connection: DatabaseConnection,
        keyword: str,
        limit: int,
        offset: int,
    ) -> list[UserOption]:
        """按姓名或邮箱搜索用户，返回当前页的用户列表。

        Args:
            connection: 调用方当前的数据库连接。
            keyword: 用于筛选业务记录的搜索词。
            limit: 最多返回或处理的记录数。
            offset: 分页查询时跳过的记录数。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT id, email, name
                FROM users
                WHERE email ILIKE %s OR name ILIKE %s
                ORDER BY id
                LIMIT %s OFFSET %s
           """,
                ("%" + keyword + "%", "%" + keyword + "%", limit, offset),
            )
            # 将数据库记录转换成响应模型，编号按接口约定转为字符串
            return [
                UserOption(id=str(row["id"]), email=row["email"], name=row["name"])
                for row in cursor.fetchall()
            ]

    def count(
        self,
        connection: DatabaseConnection,
        keyword: str,
    ) -> int:
        """统计姓名或邮箱符合搜索条件的用户总数。

        Args:
            connection: 调用方当前的数据库连接。
            keyword: 用于筛选业务记录的搜索词。

        Returns:
            本次操作统计或处理的记录数量。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM users
                WHERE email ILIKE %s OR name ILIKE %s
                """,
                ("%" + keyword + "%", "%" + keyword + "%"),
            )
            row = cursor.fetchone()
            assert row is not None
            return int(row[0])

    def update_profile(
        self,
        connection: DatabaseConnection,
        user_id: int,
        data: ProfileUpdate,
    ) -> None:
        """保存服务层整理后的资料，并更新资料修改时间。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
            data: 此次请求中待校验并处理的业务表单。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE USERS
                SET name = %s, phone = %s, gender = %s, education = %s,
                    professional_title = %s, institution = %s,
                    department = %s, postal_code = %s,
                    address = %s, homepage = %s, biography = %s, photo_file_id = %s,
                    updated_at = clock_timestamp()
                WHERE id = %s
                """,
                (
                    data.name, data.phone, data.gender, data.education,
                    data.professional_title, data.institution,
                    data.department, data.postal_code,
                    data.address, data.homepage, data.biography, data.photo_file_id, user_id,
                ),
            )
