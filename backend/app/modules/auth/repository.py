"""提供账号认证的数据库查询及写入。"""

import math
from datetime import datetime
from typing import cast
from psycopg2.extensions import connection as DatabaseConnection
from app.modules.auth.types import AuthUser, LoginCandidate, SessionUser
from psycopg2.extras import RealDictCursor


class AuthRepository:
    """访问账号认证所需的数据库记录。"""
    def create_user(
        self, connection: DatabaseConnection, email: str,
        password_hash: str, expires_at: datetime,
    ) -> int:
        """创建需要首次改密的账号，返回新用户编号。

        Args:
            connection: 调用方当前的数据库连接。
            email: 用户邮箱地址。
            password_hash: 保存的密码哈希。
            expires_at: 会话、凭证或任务的有效期截止时间。

        Returns:
            所创建记录的内部编号。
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
        """根据登录邮箱查询账号及对应的登录凭据。

        Args:
            connection: 调用方当前的数据库连接。
            email: 用户邮箱地址。

        Returns:
            登录校验需要的账号编号和密码哈希。邮箱不存在时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("SELECT id, password_hash FROM users WHERE email = %s", (email,))
            return cast(LoginCandidate | None, cursor.fetchone())

    def lock_user(self, connection: DatabaseConnection, user_id: int) -> AuthUser | None:
        """查询需要在当前事务中独占修改的用户记录。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。

        Returns:
            账号的凭据与认证状态。账号不存在时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""
                SELECT id, name, password_hash, must_change_password,
                       initial_password_expires_at, is_platform_admin
                FROM users WHERE id = %s FOR UPDATE
            """, (user_id,))
            return cast(AuthUser | None, cursor.fetchone())

    def create_session(self, connection: DatabaseConnection, token_hash: str, user_id: int, expires_at: datetime) -> None:
        """保存登录用户的会话凭证和对应的过期时间。

        Args:
            connection: 调用方当前的数据库连接。
            token_hash: 认证凭证的哈希值。
            user_id: 目标用户账号的编号。
            expires_at: 会话、凭证或任务的有效期截止时间。
        """
        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO user_sessions (token_hash, user_id, expires_at)
                VALUES (%s, %s, %s)
            """, (token_hash, user_id, expires_at))

    def find_session(self, connection: DatabaseConnection, token_hash: str) -> SessionUser | None:
        """查询指定会话凭证是否仍有效及其对应的用户。

        Args:
            connection: 调用方当前的数据库连接。
            token_hash: 认证凭证的哈希值。

        Returns:
            已识别的会话用户。凭证失效或未提供时返回 None。
        """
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

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
            password_hash: 保存的密码哈希。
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
        """撤销指定凭证对应的登录会话并记录撤销时间。

        Args:
            connection: 调用方当前的数据库连接。
            token_hash: 认证凭证的哈希值。
        """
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

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
            password_hash: 保存的密码哈希。
            expires_at: 会话、凭证或任务的有效期截止时间。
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

    def resend_wait(self, connection: DatabaseConnection, user_id: int) -> int:
        """计算再次申请初始密码需要等待的秒数，0 表示可以申请。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。

        Returns:
            本次操作统计或处理的记录数量。
        """
        with connection.cursor() as cursor:
            # 统计近一小时内初始密码邮件的次数以及最早、最近生成时间
            cursor.execute(
                """
                SELECT count(*), min(times.created_at), max(times.created_at), clock_timestamp()
                FROM users u, unnest(u.initial_password_times) AS times(created_at)
                WHERE u.id = %s
                  AND times.created_at > clock_timestamp() - INTERVAL '1 hour'
                """,
                (user_id,),
            )
            row = cursor.fetchone()
            assert row is not None
            count, first, last, now = row

            # 单次重发至少间隔 60 秒；一小时内满 5 次需等待最早一条滑出窗口
            wait = (
                max(0, math.ceil(60 - (now - last).total_seconds()))
                if last is not None
                else 0
            )
            if count >= 5:
                wait = max(wait, math.ceil(3600 - (now - first).total_seconds()))
            return wait

    def record_password_request(self, connection: DatabaseConnection, user_id: int) -> None:
        """记录本次初始密码申请，仅保留近一小时的时间用于重发限频。"""
        with connection.cursor() as cursor:
            cursor.execute("""
                UPDATE users SET initial_password_times = array_append(
                    ARRAY(SELECT t FROM unnest(initial_password_times) AS t
                          WHERE t > clock_timestamp() - INTERVAL '1 hour'),
                    clock_timestamp()
                ) WHERE id = %s
            """, (user_id,))
