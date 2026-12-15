import smtplib
from email.message import EmailMessage
from ssl import SSLContext

import pytest

from app.modules.notifications.mail_smtp import SmtpSender, SmtpSettings


def test_smtp_sender_uses_tls_and_plain_text(monkeypatch: pytest.MonkeyPatch) -> None:
    messages: list[EmailMessage] = []
    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: int, context: SSLContext) -> None:
            assert (host, port, timeout) == ("smtp.example.com", 465, 15)
            assert context.check_hostname

        def login(self, username: str, password: str) -> None:
            assert (username, password) == ("sender@example.com", "test-only")

        def send_message(self, message: EmailMessage, from_addr: str, to_addrs: list[str]) -> dict[str, tuple[int, bytes]]:
            assert from_addr == "sender@example.com" and to_addrs == ["recipient@example.com"]
            messages.append(message)
            return {}

        def close(self) -> None:
            pass
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    settings = SmtpSettings.model_validate({"host": "smtp.example.com", "username": "sender@example.com",
                                            "sender": "sender@example.com", "password": "test-only"})
    SmtpSender(settings).send("recipient@example.com", "初始密码", "测试正文")
    assert len(messages) == 1 and messages[0].get_content_type() == "text/plain"
    assert messages[0].get_content().strip() == "测试正文"
