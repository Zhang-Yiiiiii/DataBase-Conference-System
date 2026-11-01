from collections import deque
from threading import Lock
from time import monotonic
import math

from app.core.errors import BusinessError


class LoginLimiter:
    # 首版单进程，重启后计数重新开始
    def __init__(self) -> None:
        self.attempts: dict[tuple[str, ...], deque[float]] = {}
        self.lock = Lock()

    def check(self, ip: str, email: str) -> None:
        """检查并记录一次登录尝试，超限时抛出异常。

        ip：请求来源地址；email：登录邮箱或调用方指定的计数标识。
        同时检查来源 IP 和 IP 与账号组合的次数。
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
        """登录成功后，清除当前 ip 与 email 组合的尝试记录。"""
        with self.lock:
            self.attempts.pop(('account', ip, email), None)


class RegistrationLimiter:
    def __init__(self) -> None:
        self.attempts: dict[str, deque[float]] = {}
        self.lock = Lock()

    def check(self, ip: str) -> None:
        """检查并记录来源 ip 的注册或重发请求，超限时返回等待秒数。"""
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
