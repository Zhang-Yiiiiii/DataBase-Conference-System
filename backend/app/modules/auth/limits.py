"""提供账号认证的请求频率控制。"""

from collections import deque
from threading import Lock
from time import monotonic
import math

from app.core.errors import BusinessError


class LoginLimiter:
    # 首版单进程，重启后计数重新开始
    """记录并限制同一来源和同一账号的登录尝试。

    Attributes:
        attempts: 按请求来源或账号记录的历史尝试时间。
        lock: True 时锁定该记录供同一事务修改。
    """
    def __init__(self) -> None:
        """建立用于记录登录尝试的内存限流状态。"""
        self.attempts: dict[tuple[str, ...], deque[float]] = {}
        self.lock = Lock()

    def check(self, ip: str, email: str) -> None:
        """检查并记录一次登录尝试，超限时抛出异常。

        Args:
            ip: 当前请求的客户端来源地址。
            email: 用户邮箱地址。

        Raises:
            BusinessError: 请求较多，请稍后重试、登录尝试过于频繁，请稍后重试。
        """
        now = monotonic()
        rules = [(('ip', ip), 60, 60), (('account', ip, email), 10, 900)]
        with self.lock:
            for key in list(self.attempts):
                if not self.attempts[key] or self.attempts[key][-1] <= now - 900:
                    del self.attempts[key]
            if len(self.attempts) >= 10000:
                raise BusinessError("TOO_MANY_REQUESTS", "请求较多，请稍后重试", 429)
            for key, limit, window in rules:
                queue = self.attempts.setdefault(key, deque())
                while queue and queue[0] <= now - window:
                    queue.popleft()
                if len(queue) >= limit:
                    raise BusinessError("TOO_MANY_REQUESTS", "登录尝试过于频繁，请稍后重试", 429)
            for key, _, _ in rules:
                self.attempts[key].append(now)

    def clear_account(self, ip: str, email: str) -> None:
        """登录成功后，清除当前 ip 与 email 组合的尝试记录。

        Args:
            ip: 当前请求的客户端来源地址。
            email: 用户邮箱地址。
        """
        with self.lock:
            self.attempts.pop(('account', ip, email), None)


class RegistrationLimiter:
    """限制同一来源的注册和初始密码重发频率。

    Attributes:
        attempts: 按请求来源或账号记录的历史尝试时间。
        lock: True 时锁定该记录供同一事务修改。
    """
    def __init__(self) -> None:
        """建立注册和重发初始密码使用的限流状态。"""
        self.attempts: dict[str, deque[float]] = {}
        self.lock = Lock()

    def check(self, ip: str) -> None:
        """记录邮箱注册或密码重发请求并判断是否限流。

        Args:
            ip: 当前请求的客户端来源地址。

        Raises:
            BusinessError: 请求较多，请稍后重试、申请过于频繁，请稍后重试。
        """
        now = monotonic()
        with self.lock:
            for key in list(self.attempts):
                queue = self.attempts[key]
                while queue and queue[0] <= now - 60:
                    queue.popleft()
                if not queue:
                    del self.attempts[key]
            if ip not in self.attempts and len(self.attempts) >= 10000:
                raise BusinessError("RATE_LIMITED", "请求较多，请稍后重试", 429, {"Retry-After": "60"})
            queue = self.attempts.setdefault(ip, deque())
            # 注册和重发共用每个来源每分钟10次的限制
            if len(queue) >= 10:
                retry_after = max(1, math.ceil(queue[0] + 60 - now))
                raise BusinessError("RATE_LIMITED", "申请过于频繁，请稍后重试", 429,
                                    {"Retry-After": str(retry_after)})
            queue.append(now)
