import pytest

from app.modules.notifications.mail_service import NotificationService
from app.modules.notifications.mail_smtp import SmtpSettings
from tests.helpers.auth import ORIGIN, TestEnvironment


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
