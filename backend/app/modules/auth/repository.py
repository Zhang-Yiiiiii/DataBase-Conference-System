from datetime import datetime
from typing import cast
from psycopg2.extensions import connection as DatabaseConnection
from app.modules.auth.types import AuthUser, LoginCandidate, SessionUser
from psycopg2.extras import RealDictCursor


class AuthRepository:
    def create_user(
        self, connection: DatabaseConnection, email: str,
        password_hash: str, expires_at: datetime,
    ) -> int:
        """创建需要首次改密的账号，返回新用户编号。

        connection：当前事务的连接；email：注册邮箱。
        password_hash：初始密码哈希；expires_at：初始密码过期时间。
        """
        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO users (email, password_hash, must_change_password, initial_password_expires_at)
                VALUES (%s, %s, TRUE, %s) RETURNING id
            """, (email, password_hash, expires_at))
            row = cursor.fetchone()
            assert row is not None
            return int(row[0])

    def find_by_email(self, connection: DatabaseConnection, email: str) -> LoginCandidate | None:
        """使用当前 connection 按邮箱查询用户编号和密码哈希，未找到返回 None。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("SELECT id, password_hash FROM users WHERE email = %s", (email,))
            return cast(LoginCandidate | None, cursor.fetchone())

    def lock_user(self, connection: DatabaseConnection, user_id: int) -> AuthUser | None:
        """按 user_id 查询并锁定用户行，锁保留到 connection 所属事务结束。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""
                SELECT id, name, password_hash, must_change_password,
                       initial_password_expires_at, is_platform_admin
                FROM users WHERE id = %s FOR UPDATE
            """, (user_id,))
            return cast(AuthUser | None, cursor.fetchone())

    def create_session(self, connection: DatabaseConnection, token_hash: str, user_id: int, expires_at: datetime) -> None:
        """保存登录会话。

        connection：当前事务连接；token_hash：会话凭证哈希。
        user_id：登录用户编号；expires_at：会话过期时间。
        """
        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO user_sessions (token_hash, user_id, expires_at)
                VALUES (%s, %s, %s)
            """, (token_hash, user_id, expires_at))

    def find_session(self, connection: DatabaseConnection, token_hash: str) -> SessionUser | None:
        """在当前 connection 中按 token_hash 查询有效会话用户，失效时返回 None。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""
                SELECT u.id, u.name, u.must_change_password, u.initial_password_expires_at,
                       u.is_platform_admin
                FROM user_sessions s JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = %s AND s.revoked_at IS NULL
                  AND s.expires_at > clock_timestamp()
            """, (token_hash,))
            return cast(SessionUser | None, cursor.fetchone())

    def change_initial_password(self, connection: DatabaseConnection, user_id: int, password_hash: str) -> None:
        """更新个人密码、记录邮箱验证时间，并撤销该账号的全部会话。

        connection：当前事务连接；user_id：用户编号；password_hash：新密码哈希。
        """
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE users SET password_hash = %s, must_change_password = FALSE,
                    initial_password_expires_at = NULL,
                    email_verified_at = COALESCE(email_verified_at, clock_timestamp()),
                    updated_at = clock_timestamp()
                WHERE id = %s
            """, (password_hash, user_id))
            cursor.execute("""
                UPDATE user_sessions SET revoked_at = clock_timestamp()
                WHERE user_id = %s AND revoked_at IS NULL
            """, (user_id,))

    def revoke_session(self, connection: DatabaseConnection, token_hash: str) -> None:
        """在当前 connection 中撤销 token_hash 对应的会话。"""
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE user_sessions SET revoked_at = clock_timestamp()
                WHERE token_hash = %s AND revoked_at IS NULL
            """, (token_hash,))

    def replace_initial_password(
        self, connection: DatabaseConnection, user_id: int,
        password_hash: str, expires_at: datetime,
    ) -> None:
        """替换初始密码及有效期，并撤销该账号的全部会话。

        connection：当前事务连接；user_id：用户编号。
        password_hash：新初始密码哈希；expires_at：新密码过期时间。
        """
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE users SET password_hash = %s, initial_password_expires_at = %s,
                    updated_at = clock_timestamp() WHERE id = %s
            """, (password_hash, expires_at, user_id))
            cursor.execute("""
                UPDATE user_sessions SET revoked_at = clock_timestamp()
                WHERE user_id = %s AND revoked_at IS NULL
            """, (user_id,))
