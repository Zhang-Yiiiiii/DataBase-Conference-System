from email.message import EmailMessage
from email.utils import formatdate
from pathlib import Path
import smtplib
import ssl

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr


class SmtpSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    host: str = Field(min_length=1)
    port: int = Field(default=465, ge=1, le=65535)
    username: EmailStr
    password: SecretStr = Field(min_length=1)
    sender: EmailStr
    timeout: int = Field(default=15, ge=1, le=30)

    @classmethod
    def load(cls, path: Path) -> "SmtpSettings":
        """从 path 指定的 JSON 文件读取并校验 SMTP 配置。"""
        return cls.model_validate_json(path.read_text(encoding="utf-8-sig"))


class SmtpSender:
    def __init__(self, settings: SmtpSettings) -> None:
        self.settings = settings

    def send(self, recipient: str, subject: str, body: str, task_id: int) -> None:
        """通过 SSL 连接发送一封纯文本邮件，失败时抛出异常。

        recipient：收件邮箱；subject：主题；body：解密后的邮件正文。
        task_id：邮件任务编号，用来生成固定的 Message-ID。
        正常结束表示 SMTP 服务器已接受邮件。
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
