from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.message import EmailMessage
from ssl import SSLContext
from typing import cast
import smtplib

from cryptography.fernet import Fernet
import pytest

from test_auth import environment, TestEnvironment
from app.core.database import Database
from app.modules.notifications.mail_repository import EmailTaskRepository
from app.modules.notifications.mail_smtp import SmtpSender, SmtpSettings
from app.modules.notifications.mail_worker import EmailWorker


class FakeSender(SmtpSender):
    def __init__(self, failure: Exception | None = None) -> None:
        self.failure = failure
        self.messages: list[tuple[str, str, str, int]] = []

    def send(self, recipient: str, subject: str, body: str, task_id: int) -> None:
        if self.failure is not None:
            raise self.failure
        self.messages.append((recipient, subject, body, task_id))


def make_worker(environment: TestEnvironment, sender: FakeSender) -> EmailWorker:
    app, _, database, _ = environment
    return EmailWorker(database, EmailTaskRepository(), sender, app.state.settings.mail_key_file)


def task_state(database: Database) -> tuple[str, int, bool, datetime | None, str | None]:
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT status, attempt_count, payload_ciphertext IS NULL, next_attempt_at, last_error
                FROM email_tasks ORDER BY id LIMIT 1
            """)
            return cast(tuple[str, int, bool, datetime | None, str | None], cursor.fetchone())


def test_worker_sends_and_clears_sensitive_content(environment: TestEnvironment) -> None:
    app, _, database, _ = environment
    app.state.auth_service.register("mail@example.com")
    sender = FakeSender()
    worker = make_worker(environment, sender)
    assert worker.run_once() is True
    assert worker.run_once() is False
    assert len(sender.messages) == 1
    assert sender.messages[0][0] == "mail@example.com"
    assert "初始密码：" in sender.messages[0][2]
    assert task_state(database) == ("sent", 1, True, None, None)


@pytest.mark.parametrize("failure, status", [
    (smtplib.SMTPAuthenticationError(535, b"secret"), "failed"),
    (TimeoutError("secret"), "uncertain"),
    (smtplib.SMTPServerDisconnected("secret"), "uncertain"),
])
def test_worker_retries_with_limit(environment: TestEnvironment, failure: Exception, status: str) -> None:
    app, _, database, _ = environment
    app.state.auth_service.register("retry@example.com")
    worker = make_worker(environment, FakeSender(failure))
    for attempt in range(1, 6):
        assert worker.run_once() is True
        state = task_state(database)
        assert state[0] == status and state[1] == attempt and state[2] is False
        assert state[4] is not None and "secret" not in state[4]
        if attempt < 5:
            assert state[3] is not None
            with database.transaction() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT EXTRACT(EPOCH FROM (next_attempt_at - clock_timestamp())) FROM email_tasks")
                    row = cursor.fetchone()
                    assert row is not None
                    remaining = float(row[0])
                    expected = (60, 300, 900, 3600)[attempt - 1]
                    assert expected - 10 < remaining <= expected
            assert worker.run_once() is False
            with database.transaction() as connection:
                with connection.cursor() as cursor:
                    cursor.execute("UPDATE email_tasks SET next_attempt_at = clock_timestamp() - INTERVAL '1 second'")
        else:
            assert state[3] is None
            assert worker.run_once() is False


@pytest.mark.parametrize("reason", ["expired", "changed", "replaced", "cancelled"])
def test_worker_skips_invalid_password_tasks(environment: TestEnvironment, reason: str) -> None:
    app, _, database, _ = environment
    app.state.auth_service.register("invalid@example.com")
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            if reason == "expired":
                cursor.execute("UPDATE email_tasks SET payload_expires_at = clock_timestamp() - INTERVAL '1 second'")
            elif reason == "changed":
                cursor.execute("UPDATE users SET must_change_password = FALSE WHERE email = 'invalid@example.com'")
            elif reason == "replaced":
                cursor.execute("UPDATE users SET initial_password_expires_at = clock_timestamp() + INTERVAL '24 hours' WHERE email = 'invalid@example.com'")
            else:
                cursor.execute("UPDATE email_tasks SET status = 'cancelled', payload_ciphertext = NULL")
    sender = FakeSender()
    make_worker(environment, sender).run_once()
    assert not sender.messages
    state = task_state(database)
    assert state[0] == "cancelled" and state[2] is True


def test_worker_recovers_lease_and_ignores_old_result(environment: TestEnvironment) -> None:
    app, _, database, _ = environment
    app.state.auth_service.register("lease@example.com")
    repository = EmailTaskRepository()
    with database.transaction() as connection:
        old = repository.claim(connection)
    assert old is not None
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE email_tasks SET locked_until = clock_timestamp() - INTERVAL '1 second'")
        repository.recover(connection)
    assert task_state(database)[0] == "uncertain"
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE email_tasks SET next_attempt_at = clock_timestamp() - INTERVAL '1 second'")
        current = repository.claim(connection)
    assert current is not None and current["attempt_count"] == 2
    with database.transaction() as connection:
        assert repository.finish(connection, old, "sent") is False
    assert task_state(database)[0] == "sending"
    with database.transaction() as connection:
        assert repository.finish(connection, current, "sent") is True
    assert task_state(database) == ("sent", 2, True, None, None)


def test_two_workers_claim_once(environment: TestEnvironment) -> None:
    app, _, _, _ = environment
    app.state.auth_service.register("parallel@example.com")
    sender = FakeSender()
    workers = [make_worker(environment, sender), make_worker(environment, sender)]
    with ThreadPoolExecutor(max_workers=2) as executor:
        list(executor.map(lambda worker: worker.run_once(), workers))
    assert len(sender.messages) == 1


def test_worker_handles_wrong_key_without_sending(environment: TestEnvironment) -> None:
    app, _, database, _ = environment
    app.state.auth_service.register("cipher@example.com")
    app.state.settings.mail_key_file.write_bytes(Fernet.generate_key())
    sender = FakeSender()
    assert make_worker(environment, sender).run_once() is True
    assert not sender.messages
    assert task_state(database)[0] == "failed"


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
    SmtpSender(settings).send("recipient@example.com", "初始密码", "测试正文", 123)
    assert len(messages) == 1 and messages[0].get_content_type() == "text/plain"
    assert messages[0].get_content().strip() == "测试正文"
