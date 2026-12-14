"""在账号或会议业务提交成功后发送通知邮件。"""

from collections.abc import AsyncIterator
from contextvars import ContextVar
from datetime import datetime
from functools import partial
import logging
from pathlib import Path

from fastapi import BackgroundTasks
from psycopg2.extensions import connection as DatabaseConnection

from app.core.database import TransactionConnection
from app.modules.notifications.mail_smtp import SmtpSender, SmtpSettings


request_tasks: ContextVar[BackgroundTasks | None] = ContextVar("request_tasks", default=None)


async def bind_mail_tasks(tasks: BackgroundTasks) -> AsyncIterator[None]:
    """让当前请求内的服务共用 FastAPI 提供的后台任务列表。"""
    token = request_tasks.set(tasks)
    try:
        yield
    finally:
        request_tasks.reset(token)


class NotificationService:
    """发送账号和会议通知，邮件正文只在内存中使用。"""

    def __init__(self, smtp_config: Path | None) -> None:
        self.smtp_config = smtp_config

    def send(self, email: str, subject: str, content: str) -> None:
        """发送一封邮件，失败时仅记录异常类型，避免泄露凭据。"""
        try:
            if self.smtp_config is None:
                raise ValueError("未配置 SMTP")
            sender = SmtpSender(SmtpSettings.load(self.smtp_config))
            sender.send(email, subject, content)
        except Exception as error:
            logging.error("邮件发送失败：%s", type(error).__name__)
        else:
            logging.info("邮件已发送：%s", subject)

    def enqueue_notice(self, connection: DatabaseConnection, email: str,
                       subject: str, content: str) -> None:
        """在业务提交成功后安排发信。

        网页请求通过后台任务在响应后发送。定时检查和命令行操作在事务结束后直接发送。
        """
        assert isinstance(connection, TransactionConnection)
        tasks = request_tasks.get()
        send = partial(self.send, email, subject, content)
        if tasks is None:
            connection.after_commit.append(send)
        else:
            connection.after_commit.append(partial(tasks.add_task, send))

    def enqueue_initial_password(
        self, connection: DatabaseConnection, email: str, password: str,
        created_at: datetime, expires_at: datetime,
    ) -> None:
        """为新用户或申请重发的用户准备初始密码邮件。"""
        body = (
            f"欢迎注册学术会议系统。\n\n登录邮箱：{email}\n初始密码：{password}\n"
            f"生成时间（UTC）：{created_at.isoformat()}\n有效期至（UTC）：{expires_at.isoformat()}\n\n"
            "请返回会议系统登录页面，使用上述邮箱和初始密码登录，并设置个人密码。\n"
            "初始密码有效期为24小时。如已申请重发，请使用最新生成的密码。"
        )
        self.enqueue_notice(connection, email, "学术会议系统：初始登录密码", body)
