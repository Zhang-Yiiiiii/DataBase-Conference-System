from collections.abc import Iterator
from fastapi import FastAPI
from httpx import Response
import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg2
from psycopg2 import sql
import pytest
from cryptography.fernet import Fernet
from threading import Barrier
from datetime import datetime
from psycopg2.extensions import connection as DatabaseConnection
from typing import cast
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import BusinessError
from app.main import create_app
from app.modules.auth.schemas import InitialPasswordRequest
from app.modules.auth.service import AuthService

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = {"Origin": "http://127.0.0.1:5173"}
OLD = "Initial-password-123"
NEW = "个人的新密码 password 456"


TestEnvironment = tuple[FastAPI, TestClient, Database, int]


@pytest.fixture
def environment(tmp_path: Path) -> Iterator[TestEnvironment]:
    config_path = os.getenv("TEST_DB_CONFIG")
    if not config_path:
        pytest.skip("设置 TEST_DB_CONFIG 后执行独立 schema 的数据库集成测试")
    schema = "auth_test_" + uuid.uuid4().hex
    config = json.loads(Path(config_path).read_text(encoding="utf-8-sig"))
    connection = psycopg2.connect(**config)
    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
                cursor.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(sql.Identifier(schema)))
                cursor.execute((ROOT / "database/001_schema.sql").read_text(encoding="utf-8"))
        key_file = tmp_path / "mail.key"
        key_file.write_bytes(Fernet.generate_key())
        settings = Settings(Path(config_path), schema, mail_key_file=key_file, file_storage_root=tmp_path / "uploads")
        app = create_app(settings)
        database = Database(settings)
        password_hash = app.state.auth_service.passwords.hash(OLD)
        with database.transaction() as current:
            with current.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO users (email, password_hash, initial_password_expires_at, name)
                    VALUES (%s, %s, clock_timestamp() + INTERVAL '24 hours', %s)
                    RETURNING id
                """, ("learner@example.com", password_hash, "学习账号"))
                row = cursor.fetchone()
                assert row is not None
                user_id = row[0]
        with TestClient(app) as client:
            yield app, client, database, user_id
    finally:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        connection.close()


def login(client: TestClient, password: str = OLD) -> Response:
    return client.post("/api/auth/login", headers=ORIGIN,
                       json={"email": " Learner@Example.com ", "password": password})


def test_full_account_flow(environment: TestEnvironment) -> None:
    app, client, database, user_id = environment
    assert client.get("/api/me").status_code == 401
    response = login(client)
    assert response.status_code == 200
    assert response.json()["must_change_password"] is True
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "SameSite=lax" in response.headers["set-cookie"]
    csrf = response.json()["csrf_token"]
    old_cookie = client.cookies.get("conference_session")
    assert client.get("/api/me").status_code == 403
    assert client.get("/api/auth/session").json()["csrf_token"] == csrf
    body = {"current_password": OLD, "new_password": NEW}
    assert client.post("/api/auth/password/initial", headers=ORIGIN, json=body).status_code == 403
    changed = client.post("/api/auth/password/initial", headers={**ORIGIN, "X-CSRF-Token": csrf}, json=body)
    assert changed.status_code == 204
    assert client.get("/api/auth/session").status_code == 401
    with pytest.raises(BusinessError):
        app.state.auth_service.resolve(old_cookie)
    assert login(client).status_code == 401
    response = login(client, NEW)
    assert response.status_code == 200
    assert response.json()["must_change_password"] is False
    profile = client.get("/api/me")
    assert profile.status_code == 200
    assert profile.json()["id"] == str(user_id)
    assert profile.json()["email"] == "learner@example.com"
    assert "password_hash" not in profile.json()
    assert "is_platform_admin" not in profile.json()
    assert profile.headers["etag"]
    assert profile.headers["cache-control"] == "no-store"
    assert client.put("/api/me", json={"name": "缺少来源校验"}).status_code == 403
    csrf = response.json()["csrf_token"]
    assert client.post("/api/auth/logout", headers={**ORIGIN, "X-CSRF-Token": csrf}, json={}).status_code == 204
    assert client.get("/api/me").status_code == 401


def test_invalid_login_and_input_do_not_expose_password(environment: TestEnvironment) -> None:
    _, client, _, _ = environment
    assert login(client, "wrong-password").status_code == 401
    missing = client.post("/api/auth/login", headers=ORIGIN, json={"email": "absent@example.com", "password": OLD})
    assert missing.json()["code"] == "INVALID_CREDENTIALS"
    response = client.post("/api/auth/login", headers=ORIGIN, json={"email": "invalid", "password": OLD})
    assert response.status_code == 422
    assert OLD not in response.text
    assert "field_errors" in response.json()


def test_origin_and_rate_limit(environment: TestEnvironment) -> None:
    _, client, _, _ = environment
    data = {"email": "learner@example.com", "password": "wrong-password"}
    assert client.post("/api/auth/login", json=data).status_code == 403
    assert client.post("/api/auth/login", headers={"Origin": "https://untrusted.example"}, json=data).status_code == 403
    for _ in range(10):
        assert client.post("/api/auth/login", headers=ORIGIN, json=data).status_code == 401
    assert client.post("/api/auth/login", headers=ORIGIN, json=data).status_code == 429


def test_expired_initial_password_and_session(environment: TestEnvironment) -> None:
    _, client, database, user_id = environment
    assert login(client).status_code == 200
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET initial_password_expires_at = clock_timestamp() - INTERVAL '1 second' WHERE id = %s", (user_id,))
    assert client.get("/api/auth/session").status_code == 401
    assert login(client).status_code == 401


def test_concurrent_password_change_has_one_winner(environment: TestEnvironment) -> None:
    app, client, _, _ = environment
    assert login(client).status_code == 200
    token = client.cookies.get("conference_session")
    data = InitialPasswordRequest(current_password=OLD, new_password=NEW)

    def change() -> bool:
        try:
            app.state.auth_service.change_initial_password(token, data)
            return True
        except BusinessError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: change(), range(2))) == [False, True]


def test_session_expiry(environment: TestEnvironment) -> None:
    _, client, database, _ = environment
    assert login(client).status_code == 200
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE user_sessions SET created_at = clock_timestamp() - INTERVAL '2 hours', expires_at = clock_timestamp() - INTERVAL '1 hour'")
    assert client.get("/api/auth/session").status_code == 401


@pytest.mark.parametrize("length, expected", [(5, 422), (6, 204), (32, 204), (33, 422)])
def test_password_length_boundaries(environment: TestEnvironment, length: int, expected: int) -> None:
    _, client, _, _ = environment
    csrf = login(client).json()["csrf_token"]
    password = "x" * length
    response = client.post("/api/auth/password/initial", headers={**ORIGIN, "X-CSRF-Token": csrf},
                           json={"current_password": OLD, "new_password": password})
    assert response.status_code == expected
    if expected == 204:
        assert login(client, password).status_code == 200
    else:
        assert login(client).status_code == 200


def test_profile_update_route(environment: TestEnvironment) -> None:
    _, client, _, user_id = environment
    csrf = login(client).json()["csrf_token"]
    headers = {**ORIGIN, "X-CSRF-Token": csrf}
    data = {"name": " 张三 ", "phone": " 13800138000 ", "gender": "female", "education": " 本科 "}
    extra_fields = {
        "professional_title": " 讲师 ", "institution": " O'Reilly大学 ",
        "department": " 计算机学院 ", "postal_code": " 001234 ",
        "address": " 广州市大学城 ", "homepage": " https://example.com/~student ",
        "biography": " 第一行\n第二行<script>alert(1)</script> ",
    }
    data.update(extra_fields)
    assert client.put("/api/me", headers=headers, json=data).status_code == 403
    assert client.post("/api/auth/password/initial", headers=headers,
                       json={"current_password": OLD, "new_password": NEW}).status_code == 204
    csrf = login(client, NEW).json()["csrf_token"]
    headers = {**ORIGIN, "X-CSRF-Token": csrf}
    before = client.get("/api/me")
    assert client.put("/api/me", headers=ORIGIN, json=data).status_code == 403
    missing_version = client.put("/api/me", headers=headers, json=data)
    assert missing_version.status_code == 422
    assert "If-Match" in missing_version.json()["field_errors"]
    assert client.get("/api/me").json() == before.json()
    headers["If-Match"] = before.headers["etag"]
    response = client.put("/api/me", headers=headers, json=data)
    assert response.status_code == 200
    assert response.json()["id"] == str(user_id)
    assert response.json()["name"] == "张三"
    assert response.json()["phone"] == "13800138000"
    assert response.json()["gender"] == "female"
    assert response.json()["education"] == "本科"
    for field, value in extra_fields.items():
        assert response.json()[field] == value.strip()
    assert response.json()["email"] == "learner@example.com"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["etag"] != before.headers["etag"]
    assert client.get("/api/me").json() == response.json()
    stale = client.put("/api/me", headers=headers, json={"name": "旧页面", "phone": "123"})
    assert stale.status_code == 409
    assert stale.json()["code"] == "PROFILE_CONFLICT"
    assert client.get("/api/me").json() == response.json()
    headers["If-Match"] = response.headers["etag"]
    assert client.put("/api/me", headers=headers, json={**data, "email": "other@example.com"}).status_code == 422
    assert client.put("/api/me", headers=headers, json={"name": "   ", "phone": "123"}).status_code == 422
    assert client.put("/api/me", headers=headers, json={**data, "gender": "man"}).status_code == 422
    assert client.put("/api/me", headers=headers, json={**data, "education": "学" * 101}).status_code == 422
    for field, limit in [("professional_title", 100), ("institution", 200), ("department", 200), ("postal_code", 20), ("address", 500), ("homepage", 2048), ("biography", 5000)]:
        assert client.put("/api/me", headers=headers, json={**data, field: "x" * (limit + 1)}).status_code == 422
    for homepage in ["example.com", "javascript:alert(1)", "ftp://example.com", "https://", "https://a b.com", "https://example.com:bad", "https://user:pass@example.com", "https://example.com\\evil", "https://example.com/\npath"]:
        invalid = client.put("/api/me", headers=headers, json={**data, "homepage": homepage})
        assert invalid.status_code == 422
        assert invalid.json()["code"] == "HOMEPAGE_NOT_VALID"
    assert client.get("/api/me").json() == response.json()
    refreshed = client.put("/api/me", headers=headers, json={"name": "最新修改", "phone": "123"})
    assert refreshed.status_code == 200
    assert refreshed.json()["name"] == "最新修改"
    assert refreshed.json()["gender"] is None
    assert refreshed.json()["education"] is None
    for field in extra_fields:
        assert refreshed.json()[field] is None
    headers["If-Match"] = refreshed.headers["etag"]
    blank = client.put("/api/me", headers=headers, json={**data, "education": "   ", **{field: "   " for field in extra_fields}})
    assert blank.status_code == 200
    assert blank.json()["education"] is None
    for field in extra_fields:
        assert blank.json()[field] is None
    assert client.get("/api/me").json() == blank.json()
    headers["If-Match"] = blank.headers["etag"]
    boundary_fields = {
        "professional_title": "职" * 100, "institution": "单" * 200,
        "department": "院" * 200, "postal_code": "0" * 20,
        "address": "地" * 500, "homepage": "https://example.com/" + "路" * (2048 - len("https://example.com/")),
        "biography": "简" * 5000,
    }
    boundary = client.put("/api/me", headers=headers, json={**data, **boundary_fields})
    assert boundary.status_code == 200
    for field, value in boundary_fields.items():
        assert boundary.json()[field] == value


def test_registration_creates_account_and_encrypted_task(environment: TestEnvironment) -> None:
    app, client, database, _ = environment
    email = "new-author@example.com"
    response = client.post("/api/auth/register", headers=ORIGIN, json={"email": " New-Author@Example.com "})
    assert response.status_code == 202
    assert set(response.json()) == {"message"}
    assert "set-cookie" not in response.headers
    assert response.headers["cache-control"] == "no-store"
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT id, password_hash, must_change_password, initial_password_expires_at, email_verified_at FROM users WHERE email = %s", (email,))
            user = cursor.fetchone()
            assert user is not None and user[2] is True and user[4] is None
            cursor.execute("SELECT payload_ciphertext, payload_expires_at, status, attempt_count, created_at FROM email_tasks WHERE recipient_email = %s", (email,))
            task = cursor.fetchone()
            assert task is not None and task[2] == "pending" and task[3] == 0
    key_file = app.state.settings.mail_key_file
    ciphertext = bytes(task[0])
    body = Fernet(key_file.read_bytes()).decrypt(ciphertext).decode("utf-8")
    password = body.split("初始密码：", 1)[1].splitlines()[0]
    assert len(password) == 16 and password.isascii() and password.isalnum()
    assert password.encode() not in ciphertext and password not in response.text
    assert app.state.auth_service.passwords.verify(user[1], password)
    assert task[1] == user[3]
    assert 86300 < (task[1] - task[4]).total_seconds() <= 86400
    duplicate = client.post("/api/auth/register", headers=ORIGIN, json={"email": email})
    assert duplicate.status_code == 202 and duplicate.json() == response.json()
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM email_tasks WHERE recipient_email = %s", (email,))
            assert cursor.fetchone() == (1,)
            cursor.execute("SELECT password_hash FROM users WHERE email = %s", (email,))
            assert cursor.fetchone() == (user[1],)
    # 重建应用后，持久密钥仍然能解密旧任务
    recreated = create_app(app.state.settings)
    assert Fernet(recreated.state.settings.mail_key_file.read_bytes()).decrypt(ciphertext).decode("utf-8") == body
    logged_in = client.post("/api/auth/login", headers=ORIGIN, json={"email": email, "password": password})
    assert logged_in.status_code == 200 and logged_in.json()["must_change_password"] is True
    assert client.get("/api/me").status_code == 403
    changed = client.post("/api/auth/password/initial", headers={**ORIGIN, "X-CSRF-Token": logged_in.json()["csrf_token"]},
                          json={"current_password": password, "new_password": NEW})
    assert changed.status_code == 204
    assert client.post("/api/auth/register", headers=ORIGIN, json={"email": email}).status_code == 202
    assert client.post("/api/auth/login", headers=ORIGIN, json={"email": email, "password": NEW}).status_code == 200


def test_registration_validation_and_rate_limit(environment: TestEnvironment) -> None:
    _, client, _, _ = environment
    payload = {"email": "learner@example.com"}
    assert client.post("/api/auth/register", json=payload).status_code == 403
    assert client.post("/api/auth/register", headers={"Origin": "https://other.example"}, json=payload).status_code == 403
    assert client.post("/api/auth/register", headers={**ORIGIN, "Content-Type": "text/plain"}, content="{}").status_code == 415
    assert client.post("/api/auth/register", headers=ORIGIN, json={"email": "invalid"}).status_code == 422
    assert client.post("/api/auth/register", headers=ORIGIN, json={**payload, "password": "not-accepted"}).status_code == 422
    for _ in range(10):
        assert client.post("/api/auth/register", headers=ORIGIN, json=payload).status_code == 202
    blocked = client.post("/api/auth/register", headers=ORIGIN, json=payload)
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["Retry-After"]) <= 60


def test_registration_rolls_back_when_queue_fails(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    app, client, database, _ = environment
    service = cast(AuthService, app.state.auth_service)
    def fail(connection: DatabaseConnection, event_key: str, recipient: str,
             subject: str, ciphertext: bytes, expires_at: datetime) -> None:
        raise psycopg2.OperationalError("private-credentials")
    monkeypatch.setattr(service.notifications.repository, "create", fail)
    response = client.post("/api/auth/register", headers=ORIGIN, json={"email": "rollback@example.com"})
    assert response.status_code == 503 and "private-credentials" not in response.text
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM users WHERE email = 'rollback@example.com'")
            assert cursor.fetchone() == (0,)
            cursor.execute("SELECT count(*) FROM email_tasks")
            assert cursor.fetchone() == (0,)


def test_registration_requires_persistent_key(environment: TestEnvironment) -> None:
    app, client, database, _ = environment
    app.state.settings.mail_key_file.unlink()
    response = client.post("/api/auth/register", headers=ORIGIN, json={"email": "no-key@example.com"})
    assert response.status_code == 503
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM users WHERE email = 'no-key@example.com'")
            assert cursor.fetchone() == (0,)


def test_concurrent_registration_keeps_one_account(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    app, _, database, _ = environment
    service = cast(AuthService, app.state.auth_service)
    original = service.repository.create_user
    barrier = Barrier(4)
    def create_together(connection: DatabaseConnection, email: str, password_hash: str, expires_at: datetime) -> int:
        barrier.wait(timeout=10)
        return original(connection, email, password_hash, expires_at)
    monkeypatch.setattr(service.repository, "create_user", create_together)
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(service.register, ["concurrent@example.com"] * 4))
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM users WHERE email = 'concurrent@example.com'")
            assert cursor.fetchone() == (1,)
            cursor.execute("SELECT count(*) FROM email_tasks WHERE recipient_email = 'concurrent@example.com'")
            assert cursor.fetchone() == (1,)
