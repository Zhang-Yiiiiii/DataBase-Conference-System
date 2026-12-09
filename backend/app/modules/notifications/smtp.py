"""提供站内消息与业务邮件的 SMTP 配置与发送。"""

from email.message import EmailMessage
from email.utils import formatdate
from pathlib import Path
import smtplib
import ssl

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr


class SmtpSettings(BaseModel):
    """保存连接 SMTP 服务器所需的发信配置。

    Attributes:
        host: 邮件服务器的地址。
        port: 连接邮件服务器的端口。
        username: 登录邮件服务器时使用的账号。
        password: 用户输入的登录密码。
        sender: 邮件使用的发件人地址。
        timeout: 连接或发送操作的等待上限。
    """
    model_config = ConfigDict(extra="forbid")
    host: str = Field(min_length=1)
    port: int = Field(default=465, ge=1, le=65535)
    username: EmailStr
    password: SecretStr = Field(min_length=1)
    sender: EmailStr
    timeout: int = Field(default=15, ge=1, le=30)

    @classmethod
    def load(cls, path: Path) -> "SmtpSettings":
        """从 path 指定的 JSON 文件读取并校验 SMTP 配置。

        Args:
            path: 需要读取的 SMTP 配置文件路径。

        Returns:
            读取 SMTP 配置后构造的发信服务器连接信息。
        """
        return cls.model_validate_json(path.read_text(encoding="utf-8-sig"))


class SmtpSender:
    """通过已配置的 SMTP 服务器发送业务邮件。

    Attributes:
        settings: 实例使用的配置，传入后应用按其设置初始化。
    """
    def __init__(self, settings: SmtpSettings) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            settings: 实例使用的配置，传入后应用按其设置初始化。
        """
        self.settings = settings

    def send(self, recipient: str, subject: str, body: str, task_id: int) -> None:
        """通过 SSL 连接发送一封纯文本邮件，失败时抛出异常。

        正常结束表示 SMTP 服务器已接受邮件。

        Args:
            recipient: 接收本次邮件的目标邮箱地址。
            subject: 邮件标题。
            body: 正文文件或待发送的邮件正文。
            task_id: 目标审稿任务的编号。
        """
        message = EmailMessage()
        message["From"] = str(self.settings.sender)
        message["To"] = recipient
        message["Subject"] = subject
        message["Date"] = formatdate(localtime=False)
        domain = str(self.settings.sender).rsplit("@", 1)[1]
        message["Message-ID"] = f"<conference-email-{task_id}@{domain}>"
        message.set_content(body)
        client = smtplib.SMTP_SSL(
            self.settings.host, self.settings.port,
            timeout=self.settings.timeout, context=ssl.create_default_context(),
        )
        try:
            client.login(str(self.settings.username), self.settings.password.get_secret_value())
            refused = client.send_message(message, from_addr=str(self.settings.sender), to_addrs=[recipient])
            if refused:
                raise smtplib.SMTPRecipientsRefused(refused)
        finally:
            # 正文已被服务器接受后，关闭连接失败不改变发送结果
            try:
                client.close()
            except OSError:
                pass
