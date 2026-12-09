"""运行初始密码邮件后台。"""
import argparse
import logging
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import Settings
from app.core.database import Database
from app.modules.notifications.mail_repository import EmailTaskRepository
from app.modules.notifications.mail_smtp import SmtpSender, SmtpSettings
from app.modules.notifications.mail_worker import EmailWorker


def main() -> None:
    # 命令行可选择仅检查配置、处理一封邮件或持续运行
    parser = argparse.ArgumentParser()
    parser.add_argument("--smtp-config", type=Path,
                        default=Path(__file__).resolve().parents[1] / "config/smtp.local.json")
    parser.add_argument("--once", action="store_true", help="最多处理一封邮件后退出")
    parser.add_argument("--check-config", action="store_true", help="只检查配置，不连接SMTP或数据库")
    args = parser.parse_args()
    # 组装数据库、任务仓储和 SMTP 发送器，交给后台进程使用
    settings = Settings.load()
    try:
        if settings.mail_key_file is None:
            raise ValueError("缺少邮件密钥")
        worker = EmailWorker(Database(settings), EmailTaskRepository(),
                             SmtpSender(SmtpSettings.load(args.smtp_config)), settings.mail_key_file)
    except (OSError, ValueError):
        parser.exit(1, "邮件配置或密钥无效，请检查本地配置文件。\n")
    if args.check_config:
        print("配置检查通过，未发送邮件。")
        return
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        if args.once:
            worker.run_once()
        else:
            worker.run_forever()
    except KeyboardInterrupt:
        print("邮件后台已停止。")
    except Exception as error:
        parser.exit(1, f"邮件后台失败：{type(error).__name__}\n")


if __name__ == "__main__":
    main()
