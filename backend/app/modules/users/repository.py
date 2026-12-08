from typing import cast
from psycopg2.extensions import connection as DatabaseConnection
from app.modules.users.types import ProfileRecord
from app.modules.users.schemas import ProfileUpdate
from psycopg2.extras import RealDictCursor
from app.modules.users.schemas import UserOption


class UserRepository:
    def find_verified_ids_by_emails(self, connection: DatabaseConnection, emails: list[str]) -> dict[str, int]:
        """按规范化邮箱查询已验证账号，返回邮箱到ID的映射，未注册或未验证的邮箱不加入。"""
        with connection.cursor() as cursor:
            cursor.execute('SELECT email,id FROM users WHERE email=ANY(%s) AND email_verified_at IS NOT NULL', (emails,))
            return {str(row[0]): int(row[1]) for row in cursor.fetchall()}

    def find_by_id(
        self,
        connection: DatabaseConnection,
        user_id: int,
        for_update: bool = False
    ) -> ProfileRecord | None:
        """查询用户的个人资料，未找到返回 None。

        connection：服务层当前事务的连接；user_id：用户编号。
        for_update：为 True 时锁定用户行，供版本检查和修改资料使用。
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

        connection：服务层当前事务的连接；user_name：需要精确匹配的姓名。
        返回记录可以通过字段名访问，例如 user["email"]。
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
        """按完整邮箱查询一位用户的个人资料，未找到返回 None。

        connection：服务层当前事务的连接。
        user_email：已去除首尾空白并转为小写的邮箱，由调用方整理。
        for_update：为 True 时锁定用户行，锁保留到当前事务结束。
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

        connection：当前事务连接；keyword：搜索关键词。
        limit：本页最多返回的数量；offset：跳过的记录数。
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

        connection：当前事务连接；keyword：与search使用相同的关键词。
        返回全部匹配人数，不受分页限制，没有匹配用户时返回0。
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

        connection：当前事务连接；user_id：用户编号；data：整理后的资料模型。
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
