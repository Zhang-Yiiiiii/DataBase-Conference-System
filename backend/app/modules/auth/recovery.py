"""提供账号认证的密码找回和重置。"""

import secrets
from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field
from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.core.errors import BusinessError
from app.modules.auth.schemas import InitialPasswordRequest
from app.modules.auth.service import AuthService


class ResetConfirm(BaseModel):
    """通过邮件一次性链接重设密码的请求表单。

    Attributes:
        token: 用于本次认证的原始凭证。
        new_password: 用户准备设置的新密码。
    """

    model_config = ConfigDict(extra='forbid')
    token: str = Field(min_length=32, max_length=128)
    new_password: str = Field(min_length=6, max_length=32)


class ResetToken(BaseModel):
    """数据库 password_reset_tokens 表中的令牌记录。

    Attributes:
        token_hash: 认证凭证的哈希值。
        user_id: 目标用户账号的编号。
        expires_at: 会话、凭证或任务的有效期截止时间。
        revoked_at: 会话或令牌被撤销的时间。
        used_at: 密码重置令牌的使用时间。
    """

    token_hash: str
    user_id: int
    expires_at: datetime
    revoked_at: datetime | None
    used_at: datetime | None


class RecoveryRepository:
    """访问账号认证所需的数据库记录。"""
    def find(self, connection: DatabaseConnection, token_hash: str, lock: bool = False) -> ResetToken | None:
        """按重置凭证的哈希值查询对应的密码重置记录。

        lock 为 True 时供确认改密使用，调用方须先锁定对应用户。

        Args:
            connection: 调用方当前的数据库连接。
            token_hash: 认证凭证的哈希值。
            lock: True 时锁定该记录供同一事务修改。

        Returns:
            与哈希匹配的重置令牌记录，没有该记录时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            query = 'SELECT token_hash, user_id, expires_at, revoked_at, used_at FROM password_reset_tokens WHERE token_hash = %s'
            cursor.execute(query + (' FOR UPDATE' if lock else ''), (token_hash,))
            row = cursor.fetchone()
            return ResetToken.model_validate(row) if row else None

    def request_allowed(self, connection: DatabaseConnection, user_id: int) -> bool:
        """判断同一账号的密码找回请求是否超过频率限制。

        同一账号每分钟最多申请 1 次，每小时最多 5 次。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。

        Returns:
            满足上述条件时返回 True，否则返回 False。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT count(*),
                       max(created_at) <= clock_timestamp() - INTERVAL '60 seconds'
                FROM password_reset_tokens
                WHERE user_id = %s AND created_at > clock_timestamp() - INTERVAL '1 hour'
                """,
                (user_id,),
            )
            row = cursor.fetchone()
            assert row is not None
            return int(row[0]) == 0 or (int(row[0]) < 5 and bool(row[1]))

    def revoke(self, connection: DatabaseConnection, user_id: int) -> None:
        """撤销该账号尚未使用的旧重置令牌，并取消队列中尚未发出的旧重置邮件。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                'UPDATE password_reset_tokens SET revoked_at = clock_timestamp() WHERE user_id = %s AND revoked_at IS NULL AND used_at IS NULL',
                (user_id,),
            )
            cursor.execute(
                """
                UPDATE email_tasks
                SET status = 'cancelled',
                    payload_ciphertext = NULL,
                    locked_until = NULL,
                    next_attempt_at = NULL
                WHERE event_key LIKE %s AND status NOT IN ('sent', 'cancelled')
                """,
                (f'password-reset:{user_id}:%',),
            )

    def create(self, connection: DatabaseConnection, user_id: int, token_hash: str, expires: datetime) -> None:
        """表里只存令牌的 SHA-256 哈希，原始令牌仅放在加密邮件链接中。

        Args:
            connection: 调用方当前的数据库连接。
            user_id: 目标用户账号的编号。
            token_hash: 认证凭证的哈希值。
            expires: 密码重置令牌失效的时间。
        """
        with connection.cursor() as cursor:
            cursor.execute(
                'INSERT INTO password_reset_tokens(token_hash, user_id, expires_at) VALUES (%s, %s, %s)',
                (token_hash, user_id, expires),
            )

    def use(self, connection: DatabaseConnection, token_hash: str) -> None:
        """记录密码重置令牌的使用时间，限制其重复使用。

        Args:
            connection: 调用方当前的数据库连接。
            token_hash: 认证凭证的哈希值。
        """
        with connection.cursor() as cursor:
            cursor.execute('UPDATE password_reset_tokens SET used_at = clock_timestamp() WHERE token_hash = %s', (token_hash,))


class RecoveryService:
    """处理账号认证的业务操作。

    Attributes:
        auth: 负责账号认证和新专家开户的服务。
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        public_url: 对外使用的系统访问地址。
    """
    def __init__(self, auth: AuthService, repository: RecoveryRepository, public_url: str) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            auth: 负责账号认证和新专家开户的服务。
            repository: 负责当前模块与数据库读写的业务仓储。
            public_url: 对外使用的系统访问地址。
        """
        self.auth = auth
        self.database = auth.database
        self.repository = repository
        self.public_url = public_url.rstrip('/')

    def request(self, email: str) -> None:
        """受理用户的密码找回申请并安排发送重置邮件。

        链接有效期为 30 分钟，仅能使用一次。账号不存在或触发频率限制时仍返回统一结果。

        Args:
            email: 用户邮箱地址。
        """
        with self.database.transaction() as connection:
            # 1. 查邮箱并锁用户行；不存在或触发同账号频率限制时静默返回
            candidate = self.auth.repository.find_by_email(connection, email)
            if candidate is None:
                return

            user = self.auth.repository.lock_user(connection, candidate['id'])
            if user is None or not self.repository.request_allowed(connection, user['id']):
                return

            # 2. 撤销旧的未使用令牌与待发邮件，保证只有最新一封邮件里的链接有效
            self.repository.revoke(connection, user['id'])

            # 3. 生成随机令牌（表里存哈希，邮件里放明文链接），同事务入队邮件
            token = secrets.token_urlsafe(32)
            digest = self.auth.token_hash(token)
            expires = self.database.now(connection) + timedelta(minutes=30)
            self.repository.create(connection, user['id'], digest, expires)

            body = (
                '请打开下面的链接设置新密码，链接30分钟内有效且只能使用一次。\n\n'
                f'{self.public_url}/#reset_token={token}\n\n'
                '如果不是本人申请，可以忽略这封邮件。'
            )
            self.auth.notifications.enqueue_notice(
                connection,
                f"password-reset:{user['id']}:{digest}",
                None,
                email,
                '学术会议系统：重置密码',
                body,
                expires,
            )

    def confirm(self, data: ResetConfirm) -> None:
        """用户凭有效的密码重置令牌设置新的登录密码。

        重置成功后令牌立即失效，旧会话与未发送的初始密码邮件一并撤销。

        Args:
            data: 此次请求中待校验并处理的业务表单。

        Raises:
            BusinessError: 链接无效或已过期，请重新申请。
        """
        # 1. 事务外先算令牌哈希与 Argon2 密码哈希（避免耗时计算占着数据库行锁）
        digest = self.auth.token_hash(data.token)
        password_hash = self.auth.passwords.hash(data.new_password)

        with self.database.transaction() as connection:
            # 2. 先查出所属 user_id，再按“先用户、后令牌”固定顺序加锁防死锁
            candidate = self.repository.find(connection, digest)
            if candidate is None:
                raise BusinessError('RESET_INVALID', '链接无效或已过期，请重新申请', 422)

            user = self.auth.repository.lock_user(connection, candidate.user_id)
            token = self.repository.find(connection, digest, lock=True)
            if (
                user is None
                or token is None
                or token.used_at
                or token.revoked_at
                or token.expires_at <= self.database.now(connection)
            ):
                raise BusinessError('RESET_INVALID', '链接无效或已过期，请重新申请', 422)

            # 3. 更新密码（同时撤销全部旧会话）、标记令牌已使用并清理残余初始密码邮件
            self.auth.repository.change_initial_password(connection, user['id'], password_hash)
            self.repository.use(connection, digest)
            self.repository.revoke(connection, user['id'])
            self.auth.notifications.repository.cancel_initial_password(connection, user['id'])

    def change(self, token: str, data: InitialPasswordRequest) -> None:
        """已完成首次改密的用户在登录后常规修改密码，成功后撤销全部旧会话。

        Args:
            token: 用于本次认证的原始凭证。
            data: 此次请求中待校验并处理的业务表单。

        Raises:
            BusinessError: 新密码不能与当前密码相同、请重新登录、请先完成首次改密。
        """
        # 1. 验证当前登录态，检查新旧密码不能相同，并在事务外计算 Argon2 哈希
        current = self.auth.resolve(token)
        if data.current_password == data.new_password:
            raise BusinessError('PASSWORD_UNCHANGED', '新密码不能与当前密码相同', 422)
        password_hash = self.auth.passwords.hash(data.new_password)

        with self.database.transaction() as connection:
            # 2. 锁用户行后复查会话有效性（防止等待锁期间刚退出或改密）
            user = self.auth.repository.lock_user(connection, current['id'])
            if user is None or self.auth.repository.find_session(connection, self.auth.token_hash(token)) is None:
                raise BusinessError('LOGIN_REQUIRED', '请重新登录', 401)
            if user['must_change_password']:
                raise BusinessError('INITIAL_PASSWORD_REQUIRED', '请先完成首次改密', 403)

            # 3. 核对当前密码正确后，更新密码并撤销旧会话和未使用的重置令牌
            if not self.auth.passwords.verify(user['password_hash'], data.current_password):
                raise BusinessError('INVALID_PASSWORD', '当前密码不正确', 422)
            self.auth.repository.change_initial_password(connection, user['id'], password_hash)
            self.repository.revoke(connection, user['id'])
