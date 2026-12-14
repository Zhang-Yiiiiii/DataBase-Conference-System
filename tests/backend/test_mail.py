import smtplib
from email.message import EmailMessage
from ssl import SSLContext

import pytest
from app.modules.notifications.mail_service import NotificationService
from app.modules.notifications.mail_smtp import SmtpSender, SmtpSettings
from test_auth import ORIGIN, TestEnvironment, environment


def test_rollback_discards_mail(environment: TestEnvironment) -> None:
    app, _, database, _ = environment
    with pytest.raises(RuntimeError):
        with database.transaction() as connection:
            app.state.auth_service.notifications.enqueue_notice(connection, "a@example.com", "标题", "内容")
            assert not app.state.outbox
            raise RuntimeError("回滚")
    assert not app.state.outbox


def test_smtp_failure_keeps_account(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch,
                                    caplog: pytest.LogCaptureFixture) -> None:
    app, client, database, _ = environment
    service = app.state.auth_service
    service.notifications = NotificationService(database.settings.database_config)
    def fail(*args: object) -> None:
        raise OSError("private-secret")
    monkeypatch.setattr(SmtpSettings, "load", fail)
    response = client.post("/api/auth/register", headers=ORIGIN, json={"email": "fail@example.com"})
    assert response.status_code == 202
    assert "邮件发送失败" in caplog.text and "private-secret" not in caplog.text
    with database.transaction() as connection:
        assert service.repository.find_by_email(connection, "fail@example.com") is not None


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
