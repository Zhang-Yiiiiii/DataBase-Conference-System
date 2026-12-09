from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import cast

from cryptography.fernet import Fernet
import psycopg2
from psycopg2.extensions import connection as DatabaseConnection
import pytest

from test_auth import environment, TestEnvironment, ORIGIN, NEW
from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.auth.service import AuthService
from app.modules.notifications.mail_repository import EmailTaskRepository


def allow_resend(database: Database) -> None:
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE email_tasks SET created_at = clock_timestamp() - INTERVAL '61 seconds'")


def latest_password(environment: TestEnvironment) -> str:
    app, _, database, _ = environment
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT payload_ciphertext FROM email_tasks ORDER BY id DESC LIMIT 1")
            row = cursor.fetchone()
            assert row is not None
    body = Fernet(app.state.settings.mail_key_file.read_bytes()).decrypt(bytes(row[0])).decode()
    return body.split("初始密码：", 1)[1].splitlines()[0]


def test_resend_replaces_password_sessions_and_old_mail(environment: TestEnvironment) -> None:
    app, client, database, _ = environment
    email = "resend@example.com"
    app.state.auth_service.register(email)
    old_password = latest_password(environment)
    logged = client.post("/api/auth/login", headers=ORIGIN, json={"email": email, "password": old_password})
    assert logged.status_code == 200
    blocked = client.post("/api/auth/initial-password/resend", headers=ORIGIN, json={"email": email})
    assert blocked.status_code == 429 and 1 <= int(blocked.headers["Retry-After"]) <= 60
    allow_resend(database)
    repository = EmailTaskRepository()
    with database.transaction() as connection:
        old_task = repository.claim(connection)
    assert old_task is not None
    response = client.post("/api/auth/initial-password/resend", headers=ORIGIN, json={"email": " Resend@Example.com "})
    assert response.status_code == 202 and set(response.json()) == {"message"}
    assert response.headers["Cache-Control"] == "no-store"
    assert client.get("/api/auth/session").status_code == 401
    assert client.post("/api/auth/login", headers=ORIGIN, json={"email": email, "password": old_password}).status_code == 401
    new_password = latest_password(environment)
    assert new_password != old_password
    logged = client.post("/api/auth/login", headers=ORIGIN, json={"email": email, "password": new_password})
    assert logged.status_code == 200 and logged.json()["must_change_password"]
    with database.transaction() as connection:
        assert repository.finish(connection, old_task, "sent") is False
        with connection.cursor() as cursor:
            cursor.execute("SELECT status, payload_ciphertext IS NULL FROM email_tasks ORDER BY id")
            assert cursor.fetchall() == [("cancelled", True), ("pending", False)]
    assert client.post("/api/auth/password/initial", headers={**ORIGIN, "X-CSRF-Token": logged.json()["csrf_token"]},
                       json={"current_password": new_password, "new_password": NEW}).status_code == 204
    assert client.post("/api/auth/initial-password/resend", headers=ORIGIN, json={"email": email}).status_code == 202
    assert client.post("/api/auth/login", headers=ORIGIN, json={"email": email, "password": NEW}).status_code == 200
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM email_tasks")
            assert cursor.fetchone() == (2,)


def test_resend_unknown_email_and_request_validation(environment: TestEnvironment) -> None:
    _, client, database, _ = environment
    path = "/api/auth/initial-password/resend"
    payload = {"email": "missing@example.com"}
    assert client.post(path, json=payload).status_code == 403
    assert client.post(path, headers=ORIGIN, json={"email": "invalid"}).status_code == 422
    assert client.post(path, headers=ORIGIN, json={**payload, "password": "ignored"}).status_code == 422
    assert client.post(path, headers=ORIGIN, json=payload).status_code == 202
    # 注册与重发共用来源频率限制
    for _ in range(9):
        assert client.post("/api/auth/register", headers=ORIGIN, json={"email": "learner@example.com"}).status_code == 202
    assert client.post(path, headers=ORIGIN, json=payload).status_code == 429
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM users WHERE email = %s", (payload["email"],))
            assert cursor.fetchone() == (0,)


def test_resend_hourly_limit_and_concurrent_requests(environment: TestEnvironment) -> None:
    app, _, database, _ = environment
    service = cast(AuthService, app.state.auth_service)
    email = "parallel-resend@example.com"
    service.register(email)
    allow_resend(database)
    def request_resend() -> str:
        try:
            service.resend_initial_password(email)
            return "accepted"
        except BusinessError as error:
            assert error.status_code == 429
            return "limited"
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: request_resend(), range(4)))
    assert results.count("accepted") == 1 and results.count("limited") == 3
    for _ in range(3):
        allow_resend(database)
        service.resend_initial_password(email)
    allow_resend(database)
    with pytest.raises(BusinessError) as blocked:
        service.resend_initial_password(email)
    assert blocked.value.status_code == 429
    assert int(blocked.value.headers["Retry-After"]) > 3000
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM email_tasks")
            assert cursor.fetchone() == (5,)
            cursor.execute("UPDATE email_tasks SET created_at = clock_timestamp() - INTERVAL '61 minutes'")
    service.resend_initial_password(email)


def test_resend_rolls_back_password_session_and_cancellation(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    app, client, database, _ = environment
    service = cast(AuthService, app.state.auth_service)
    email = "rollback-resend@example.com"
    service.register(email)
    old_password = latest_password(environment)
    assert client.post("/api/auth/login", headers=ORIGIN, json={"email": email, "password": old_password}).status_code == 200
    allow_resend(database)
    def fail(connection: DatabaseConnection, event_key: str, recipient: str,
             subject: str, ciphertext: bytes, expires_at: datetime) -> None:
        raise psycopg2.OperationalError("private-secret")
    monkeypatch.setattr(service.notifications.repository, "create", fail)
    response = client.post("/api/auth/initial-password/resend", headers=ORIGIN, json={"email": email})
    assert response.status_code == 503 and "private-secret" not in response.text
    assert client.get("/api/auth/session").status_code == 200
    assert client.post("/api/auth/login", headers=ORIGIN, json={"email": email, "password": old_password}).status_code == 200
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT status, payload_ciphertext IS NOT NULL FROM email_tasks")
            assert cursor.fetchall() == [("pending", True)]
