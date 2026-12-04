from datetime import datetime, timedelta
import secrets
from pydantic import BaseModel, ConfigDict, Field
from psycopg2.extensions import connection as DatabaseConnection
from app.core.errors import BusinessError
from app.modules.auth.service import AuthService
from app.modules.auth.schemas import InitialPasswordRequest


class ResetConfirm(BaseModel):
    model_config = ConfigDict(extra='forbid')
    token: str = Field(min_length=32, max_length=128)
    new_password: str = Field(min_length=6, max_length=32)


class ResetToken(BaseModel):
    token_hash: str
    user_id: int
    expires_at: datetime
    revoked_at: datetime | None
    used_at: datetime | None


class RecoveryRepository:
    def find(self, connection: DatabaseConnection, token_hash: str, lock: bool = False) -> ResetToken | None:
        """读取令牌；确认改密时先锁用户，再用lock锁令牌。"""
        from psycopg2.extras import RealDictCursor
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            query = 'SELECT token_hash,user_id,expires_at,revoked_at,used_at FROM password_reset_tokens WHERE token_hash=%s'
            cursor.execute(query+(' FOR UPDATE' if lock else ''),(token_hash,))
            row = cursor.fetchone()
            return ResetToken.model_validate(row) if row else None

    def request_allowed(self, connection: DatabaseConnection, user_id: int) -> bool:
        """按已保存记录限制同账号一分钟一次、每小时五次。"""
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*),max(created_at) <= clock_timestamp()-INTERVAL '60 seconds' FROM password_reset_tokens WHERE user_id=%s AND created_at>clock_timestamp()-INTERVAL '1 hour'",(user_id,))
            row = cursor.fetchone()
            assert row is not None
            return int(row[0]) == 0 or (int(row[0]) < 5 and bool(row[1]))

    def revoke(self, connection: DatabaseConnection, user_id: int) -> None:
        """撤销尚未使用的令牌和未完成的重置邮件。"""
        with connection.cursor() as cursor:
            cursor.execute('UPDATE password_reset_tokens SET revoked_at=clock_timestamp() WHERE user_id=%s AND revoked_at IS NULL AND used_at IS NULL',(user_id,))
            cursor.execute("UPDATE email_tasks SET status='cancelled',payload_ciphertext=NULL,locked_until=NULL,next_attempt_at=NULL WHERE event_key LIKE %s AND status NOT IN ('sent','cancelled')",(f'password-reset:{user_id}:%',))

    def create(self, connection: DatabaseConnection, user_id: int, token_hash: str, expires: datetime) -> None:
        """只保存令牌哈希，原令牌留在加密邮件里。"""
        with connection.cursor() as cursor:
            cursor.execute('INSERT INTO password_reset_tokens(token_hash,user_id,expires_at) VALUES (%s,%s,%s)',(token_hash,user_id,expires))

    def use(self, connection: DatabaseConnection, token_hash: str) -> None:
        """在修改密码的同一事务中标记令牌已使用。"""
        with connection.cursor() as cursor:
            cursor.execute('UPDATE password_reset_tokens SET used_at=clock_timestamp() WHERE token_hash=%s',(token_hash,))


class RecoveryService:
    def __init__(self, auth: AuthService, repository: RecoveryRepository, public_url: str) -> None:
        self.auth = auth
        self.database = auth.database
        self.repository = repository
        self.public_url = public_url.rstrip('/')

    def request(self, email: str) -> None:
        """生成 30 分钟有效的一次性重置链接并入队邮件（账号不存在或限流时静默返回）。

        Args:
            email: 已规范化的申请邮箱。
        """
        with self.database.transaction() as connection:
            candidate = self.auth.repository.find_by_email(connection,email)
            if candidate is None:
                return
            user = self.auth.repository.lock_user(connection,candidate['id'])
            if user is None or not self.repository.request_allowed(connection,user['id']):
                return
            # 撤销旧的未使用令牌与待发邮件，保证仅最新链接有效
            self.repository.revoke(connection,user['id'])
            token = secrets.token_urlsafe(32)
            digest = self.auth.token_hash(token)
            expires = self.database.now(connection)+timedelta(minutes=30)
            self.repository.create(connection,user['id'],digest,expires)
            body = f'请打开下面的链接设置新密码，链接30分钟内有效且只能使用一次。\n\n{self.public_url}/#reset_token={token}\n\n如果不是本人申请，可以忽略这封邮件。'
            self.auth.notifications.enqueue_notice(connection,f"password-reset:{user['id']}:{digest}",None,email,'学术会议系统：重置密码',body,expires)

    def confirm(self, data: ResetConfirm) -> None:
        """校验一次性重置令牌并更新密码，同事务消费令牌并撤销全部旧会话与初始密码邮件。

        Args:
            data: 包含原始重置令牌与新密码的请求模型。

        Raises:
            BusinessError: 令牌不存在、已使用、已撤销或已过期(422)时抛出。
        """
        digest = self.auth.token_hash(data.token)
        password_hash = self.auth.passwords.hash(data.new_password)
        with self.database.transaction() as connection:
            candidate = self.repository.find(connection,digest)
            if candidate is None:
                raise BusinessError('RESET_INVALID','链接无效或已过期，请重新申请',422)
            # 先锁用户再锁令牌，与改密和重发流程保持统一加锁顺序
            user = self.auth.repository.lock_user(connection,candidate.user_id)
            token = self.repository.find(connection,digest,lock=True)
            if user is None or token is None or token.used_at or token.revoked_at or token.expires_at <= self.database.now(connection):
                raise BusinessError('RESET_INVALID','链接无效或已过期，请重新申请',422)
            self.auth.repository.change_initial_password(connection,user['id'],password_hash)
            self.repository.use(connection,digest)
            self.repository.revoke(connection,user['id'])
            self.auth.notifications.repository.cancel_initial_password(connection,user['id'])

    def change(self, token: str, data: InitialPasswordRequest) -> None:
        """已完成首次改密的用户常规修改密码，并撤销全部旧会话与未使用重置令牌。

        Args:
            token: Cookie 中的原始会话凭证。
            data: 包含当前密码与新密码的请求模型。

        Raises:
            BusinessError: 会话失效(401)、尚未完成首次改密(403)、新旧密码相同或当前密码错误(422)时抛出。
        """
        current = self.auth.resolve(token)
        if data.current_password == data.new_password:
            raise BusinessError('PASSWORD_UNCHANGED','新密码不能与当前密码相同',422)
        password_hash = self.auth.passwords.hash(data.new_password)
        with self.database.transaction() as connection:
            user = self.auth.repository.lock_user(connection,current['id'])
            # 取得用户锁后复查会话有效性，防止并发退出或改密
            if user is None or self.auth.repository.find_session(connection,self.auth.token_hash(token)) is None:
                raise BusinessError('LOGIN_REQUIRED','请重新登录',401)
            if user['must_change_password']:
                raise BusinessError('INITIAL_PASSWORD_REQUIRED','请先完成首次改密',403)
            if not self.auth.passwords.verify(user['password_hash'],data.current_password):
                raise BusinessError('INVALID_PASSWORD','当前密码不正确',422)
            self.auth.repository.change_initial_password(connection,user['id'],password_hash)
            self.repository.revoke(connection,user['id'])
