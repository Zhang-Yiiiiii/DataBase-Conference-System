"""创建本地学习账号，运行位置为 backend。"""
import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import Settings
from app.core.database import Database
from app.modules.auth.passwords import PasswordService
from app.modules.auth.schemas import LoginRequest


def main() -> None:
    parser = argparse.ArgumentParser(description="创建普通开发账号，首次登录必须改密")
    parser.add_argument("--email", required=True)
    args = parser.parse_args()
    password = getpass.getpass("初始密码（6～32 个字符，不显示输入）: ")
    if not 6 <= len(password) <= 32:
        raise SystemExit("初始密码长度需要为 6～32 个字符")
    if password != getpass.getpass("再次输入初始密码: "):
        raise SystemExit("两次密码不一致")
    data = LoginRequest(email=args.email, password=password)
    password_hash = PasswordService().hash(password)
    with Database(Settings.load()).transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM users WHERE email = %s", (str(data.email),))
            if cursor.fetchone():
                raise SystemExit("账号已存在，未修改原账号")
            cursor.execute("""
                INSERT INTO users (email, password_hash, initial_password_expires_at)
                VALUES (%s, %s, clock_timestamp() + INTERVAL '24 hours')
            """, (str(data.email), password_hash))
    print("开发账号已创建，初始密码 24 小时有效。首次登录后请修改密码。")


if __name__ == "__main__":
    main()
