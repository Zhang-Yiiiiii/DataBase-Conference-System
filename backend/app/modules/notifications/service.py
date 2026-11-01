from datetime import datetime
from pathlib import Path
import secrets

from cryptography.fernet import Fernet
from psycopg2.extensions import connection as DatabaseConnection

from app.core.errors import BusinessError
from app.modules.notifications.repository import EmailTaskRepository


class NotificationService:
    def __init__(self, repository: EmailTaskRepository, key_file: Path | None) -> None:
        self.repository = repository
        self.key_file = key_file

    def enqueue_task_open(self, connection: DatabaseConnection, task_id: int, notification_id: int,
                          email: str, content: str, expires_at: datetime) -> None:
        """在消息所在事务内保存任务开放邮件，notification_id用于关联站内消息。

        expires_at为提醒邮件的投递有效期，过期不影响站内消息和评审任务。
        """
        self.enqueue_notice(connection,f'task-open:{task_id}',notification_id,email,
                            '学术会议系统：评审任务已开放',content,expires_at)

    def enqueue_notice(self, connection: DatabaseConnection, event_key: str, notification_id: int | None,
                       email: str, subject: str, content: str, expires_at: datetime) -> None:
        """加密业务提醒并关联站内消息，和业务事实共用事务。"""
        try:
            if self.key_file is None:
                raise ValueError('缺少邮件密钥')
            cipher = Fernet(self.key_file.read_bytes().strip())
        except (OSError, ValueError):
            raise BusinessError('SERVICE_UNAVAILABLE', '通知服务暂不可用', 503) from None
        self.repository.create(connection, event_key, email, subject,
                               cipher.encrypt(content.encode('utf-8')), expires_at, notification_id)

    def enqueue_initial_password(
        self, connection: DatabaseConnection, user_id: int, email: str,
        password: str, created_at: datetime, expires_at: datetime,
    ) -> None:
        """加密初始密码邮件正文，并写入待发送任务。

        connection：创建或修改账号时使用的同一个事务连接。
        user_id：收件账号编号；email：收件邮箱；password：明文初始密码。
        created_at、expires_at：密码生成时间和过期时间。
        本方法只保存任务，后台进程负责实际发送。
        """
        try:
            if self.key_file is None:
                raise ValueError("缺少邮件密钥配置")
            cipher = Fernet(self.key_file.read_bytes().strip())
        except (OSError, ValueError):
            raise BusinessError("SERVICE_UNAVAILABLE", "注册服务暂不可用，请稍后重试", 503) from None
        body = (
            f"欢迎注册学术会议系统。\n\n登录邮箱：{email}\n初始密码：{password}\n"
            f"生成时间（UTC）：{created_at.isoformat()}\n有效期至（UTC）：{expires_at.isoformat()}\n\n"
            "请返回会议系统登录页面，使用上述邮箱和初始密码登录，并设置个人密码。\n"
            "初始密码有效期为24小时。如已申请重发，请使用最新生成的密码。"
        )
        self.repository.create(
            connection, f"initial-password:{user_id}:{secrets.token_hex(16)}", email,
            "学术会议系统：初始登录密码", cipher.encrypt(body.encode("utf-8")), expires_at,
        )
