"""提供账号认证的密码生成与校验。"""

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
import secrets
import string


class PasswordService:
    """管理密码的哈希、验证和初始密码生成。

    Attributes:
        hasher: 生成与验证密码哈希的组件。
        dummy_hash: 账号不存在时用于执行等效校验的密码哈希。
    """
    def __init__(self) -> None:
        """初始化密码校验器及未注册账号的占位哈希。"""
        self.hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
        self.dummy_hash = self.hash("unregistered-account-placeholder")

    def hash(self, password: str) -> str:
        """把明文密码转换成用于保存的 Argon2 哈希值。

        Args:
            password: 用户输入的登录密码。

        Returns:
            可持久化并用于后续登录验证的密码哈希。
        """
        return self.hasher.hash(password)

    def generate_initial_password(self) -> str:
        """随机生成 16 位初始密码，供注册和重发使用。

        Returns:
            为新建账号或重发流程生成的随机初始密码。
        """
        return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(16))

    def verify(self, password_hash: str, password: str) -> bool:
        """将输入密码与已保存的 password_hash 比较，返回是否匹配。

        Args:
            password_hash: 保存的密码哈希。
            password: 用户输入的登录密码。

        Returns:
            密码与已保存哈希匹配时返回 True。
        """
        try:
            return self.hasher.verify(password_hash, password)
        except (VerificationError, InvalidHashError):
            return False
