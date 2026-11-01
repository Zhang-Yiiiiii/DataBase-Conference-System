"""创建本地邮件加密密钥。"""
import argparse
from pathlib import Path

from cryptography.fernet import Fernet


def main() -> None:
    # 从命令行读取目标路径，创建密钥文件
    parser = argparse.ArgumentParser()
    parser.add_argument("--path", type=Path,
                        default=Path(__file__).resolve().parents[1] / "config/mail.key")
    args = parser.parse_args()
    args.path.parent.mkdir(parents=True, exist_ok=True)
    try:
        # 已有密钥不能覆盖，否则旧邮件无法解密
        with args.path.open("xb") as target:
            target.write(Fernet.generate_key())
    except FileExistsError:
        print("密钥文件已存在，保持不变。")
        return
    print("邮件加密密钥已创建，请保留此文件并排除在提交包之外。")


if __name__ == "__main__":
    main()
