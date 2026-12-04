from app.core.database import Database
from app.modules.auth.repository import AuthRepository
from app.modules.auth.passwords import PasswordService
from app.modules.auth.schemas import InitialPasswordRequest
from app.modules.auth.types import SessionUser, SessionData
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from app.core.errors import BusinessError
import psycopg2
from app.modules.notifications.service import NotificationService


class AuthService:
    def __init__(self, database: Database, repository: AuthRepository, passwords: PasswordService, csrf_secret: str,
                 notifications: NotificationService) -> None:
        self.database = database
        self.repository = repository
        self.passwords = passwords
        self.csrf_secret = csrf_secret.encode()
        self.notifications = notifications

    def register(self, email: str) -> None:
        """通过邮箱创建新账号并同事务入队初始密码邮件，已有邮箱直接静默返回。

        Args:
            email: 已规范化的注册邮箱。

        Raises:
            BusinessError: 数据库或邮件加密服务暂不可用(503)时抛出。
        """
        password = self.passwords.generate_initial_password()
        password_hash = self.passwords.hash(password)
        try:
            # 账号和邮件任务一起提交
            with self.database.transaction() as connection:
                if self.repository.find_by_email(connection, email) is not None:
                    return
                created_at = self.database.now(connection)
                expires_at = created_at + timedelta(hours=24)
                user_id = self.repository.create_user(connection, email, password_hash, expires_at)
                self.notifications.enqueue_initial_password(
                    connection, user_id, email, password, created_at, expires_at,
                )
        except psycopg2.errors.UniqueViolation:
            # 事务回滚后重新查询，确认同邮箱账号已由另一个请求创建
            try:
                with self.database.transaction() as connection:
                    if self.repository.find_by_email(connection, email) is not None:
                        return
            except (psycopg2.Error, OSError):
                pass
            raise BusinessError("SERVICE_UNAVAILABLE", "注册服务暂不可用，请稍后重试", 503) from None
        except (psycopg2.Error, OSError):
            raise BusinessError("SERVICE_UNAVAILABLE", "注册服务暂不可用，请稍后重试", 503) from None

    def token_hash(self, token: str) -> str:
        """计算会话凭证的哈希值，供数据库保存和查询。"""
        return hashlib.sha256(token.encode()).hexdigest()

    def resend_initial_password(self, email: str) -> None:
        """为尚未完成首次改密的账号重新生成 24 小时初始密码并入队邮件。

        不存在或已完成改密的账号静默返回，避免泄露账号存在性。

        Args:
            email: 申请重发的规范化邮箱。

        Raises:
            BusinessError: 触发同邮箱频率限制(429，附 Retry-After)或底层服务不可用(503)时抛出。
        """
        password = self.passwords.generate_initial_password()
        password_hash = self.passwords.hash(password)
        try:
            with self.database.transaction() as connection:
                candidate = self.repository.find_by_email(connection, email)
                if candidate is None:
                    return
                user = self.repository.lock_user(connection, candidate["id"])
                if user is None or not user["must_change_password"]:
                    return
                wait = self.notifications.repository.resend_wait(connection, user["id"])
                if wait > 0:
                    raise BusinessError("RATE_LIMITED", "申请过于频繁，请稍后重试", 429,
                                        {"Retry-After": str(wait)})
                created_at = self.database.now(connection)
                expires_at = created_at + timedelta(hours=24)
                # 密码替换、旧会话撤销和邮件替换一起提交
                self.repository.replace_initial_password(connection, user["id"], password_hash, expires_at)
                self.notifications.repository.cancel_initial_password(connection, user["id"])
                self.notifications.enqueue_initial_password(
                    connection, user["id"], email, password, created_at, expires_at,
                )
        except (psycopg2.Error, OSError):
            raise BusinessError("SERVICE_UNAVAILABLE", "重发服务暂不可用，请稍后重试", 503) from None

    def csrf_token(self, token: str) -> str:
        """根据会话凭证 token 和服务端密钥生成 CSRF 校验值。"""
        return hmac.new(self.csrf_secret, ("csrf:" + token).encode(), hashlib.sha256).hexdigest()

    def describe_session(self, user: SessionUser, token: str) -> SessionData:
        """整理前端所需的登录会话概要信息（含下一步动作与 CSRF 校验值）。"""
        return {
            "user_id": str(user["id"]), "name": user["name"],
            "is_platform_admin": user["is_platform_admin"],
            "must_change_password": user["must_change_password"],
            "next_action": "change_password" if user["must_change_password"] else "workspace",
            "csrf_token": self.csrf_token(token),
        }

    def require_current_initial_password(self, user: SessionUser) -> None:
        """检查 user 的初始密码有效期，过期时要求重新获取密码。"""
        if user["must_change_password"]:
            deadline = user["initial_password_expires_at"]
            if deadline is None or deadline <= datetime.now(timezone.utc):
                raise BusinessError("INITIAL_PASSWORD_EXPIRED", "初始密码已过期", 401)

    def login(self, email: str, password: str) -> tuple[str, int, SessionData]:
        """校验账号密码并签发服务器端登录会话。

        Args:
            email: 已规范化的登录邮箱。
            password: 用户输入的明文密码。

        Returns:
            三元组 (token, lifetime, session_data)：
                - token: 写入 HttpOnly Cookie 的原始随机会话凭证。
                - lifetime: 会话有效秒数（首次改密 900 秒，正常登录 28800 秒）。
                - session_data: 返回给前端的用户状态与 CSRF 令牌。

        Raises:
            BusinessError: 邮箱/密码错误或初始密码已过期(401)时抛出。
        """
        with self.database.transaction() as connection:
            candidate = self.repository.find_by_email(connection, email)
        # 邮箱不存在时也进行一次密码验证，使两种情况的处理过程接近
        stored_hash = candidate["password_hash"] if candidate else self.passwords.dummy_hash
        valid = self.passwords.verify(stored_hash, password)
        if not candidate or not valid:
            raise BusinessError("INVALID_CREDENTIALS", "邮箱或密码不正确", 401)
        # 锁定用户后复核密码，避免并发改密后仍能登录
        with self.database.transaction() as connection:
            user = self.repository.lock_user(connection, candidate["id"])
            if not user or user["password_hash"] != stored_hash:
                raise BusinessError("INVALID_CREDENTIALS", "邮箱或密码不正确", 401)
            self.require_current_initial_password(user)
            # 首次改密会话保留十五分钟，普通登录会话保留八小时
            lifetime = 900 if user["must_change_password"] else 28800
            token = secrets.token_urlsafe(32)
            expires_at = datetime.now(timezone.utc) + timedelta(seconds=lifetime)
            self.repository.create_session(connection, self.token_hash(token), user["id"], expires_at)
        return token, lifetime, self.describe_session(user, token)

    def resolve(self, token: str | None) -> SessionUser:
        """根据 Cookie 中的 token 查询有效会话，失效或初始密码过期时抛出 401。"""
        if not token or len(token) > 128:
            raise BusinessError("LOGIN_REQUIRED", "请先登录", 401)
        with self.database.transaction() as connection:
            user = self.repository.find_session(connection, self.token_hash(token))
        if not user:
            raise BusinessError("LOGIN_REQUIRED", "登录已失效，请重新登录", 401)
        self.require_current_initial_password(user)
        return user

    def change_initial_password(self, token: str, data: InitialPasswordRequest) -> None:
        """完成首次强制改密，并同事务撤销全部旧会话与未使用的密码重置令牌。

        Args:
            token: Cookie 中的原始会话凭证。
            data: 包含当前初始密码与新密码的请求模型。

        Raises:
            BusinessError: 会话失效或初始密码过期(401)、已完成首次改密(409)、
                新旧密码相同或当前密码错误(422)时抛出。
        """
        current = self.resolve(token)
        if data.current_password == data.new_password:
            raise BusinessError("PASSWORD_UNCHANGED", "新密码不能与当前密码相同")
        # 密码哈希计算耗时较长，放在事务外执行以避免延长行锁持有时间
        new_hash = self.passwords.hash(data.new_password)
        with self.database.transaction() as connection:
            user = self.repository.lock_user(connection, current["id"])
            # 等待用户行锁期间会话可能已被撤销，需要再次查询
            session = self.repository.find_session(connection, self.token_hash(token))
            if not user or not session:
                raise BusinessError("LOGIN_REQUIRED", "登录已失效，请重新登录", 401)
            if not user["must_change_password"]:
                raise BusinessError("PASSWORD_ALREADY_CHANGED", "已完成首次改密", 409)
            self.require_current_initial_password(user)
            if not self.passwords.verify(user["password_hash"], data.current_password):
                raise BusinessError("INVALID_PASSWORD", "当前密码不正确", 422)
            self.repository.change_initial_password(connection, user["id"], new_hash)
            from app.modules.auth.recovery import RecoveryRepository
            RecoveryRepository().revoke(connection,user["id"])

    def logout(self, token: str) -> None:
        """根据原始会话凭证 token 撤销当前登录会话。"""
        with self.database.transaction() as connection:
            self.repository.revoke_session(connection, self.token_hash(token))
