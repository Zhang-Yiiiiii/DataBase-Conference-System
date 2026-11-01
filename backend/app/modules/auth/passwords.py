from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
import secrets
import string


class PasswordService:
    def __init__(self) -> None:
        self.hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
        self.dummy_hash = self.hash("unregistered-account-placeholder")

    def hash(self, password: str) -> str:
        """把明文密码转换成用于保存的 Argon2 哈希值。"""
        return self.hasher.hash(password)

    def generate_initial_password(self) -> str:
        """随机生成 16 位初始密码，供注册和重发使用。"""
        return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(16))

    def verify(self, password_hash: str, password: str) -> bool:
        """将输入密码与已保存的 password_hash 比较，返回是否匹配。"""
        try:
            return self.hasher.verify(password_hash, password)
        except (VerificationError, InvalidHashError):
            return False
