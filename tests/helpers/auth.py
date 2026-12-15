import json
import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from psycopg2 import sql

from app.core.config import Settings
from app.core.database import Database
from app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = {"Origin": "http://127.0.0.1:5173"}
OLD = "Initial-password-123"
NEW = "个人的新密码 password 456"
TestEnvironment = tuple[FastAPI, TestClient, Database, int]


def create_environment(tmp_path: Path) -> Iterator[TestEnvironment]:
    """在独立的数据库模式和临时上传目录中准备测试账号，结束时清理。"""
    config_path = os.getenv("TEST_DB_CONFIG")
    if not config_path:
        pytest.skip("设置 TEST_DB_CONFIG 后执行独立 schema 的数据库集成测试")
    schema = "conference_test_" + uuid.uuid4().hex
    config = json.loads(Path(config_path).read_text(encoding="utf-8-sig"))
    connection = psycopg2.connect(**config)
    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
                cursor.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(sql.Identifier(schema)))
                cursor.execute((ROOT / "database/001_schema.sql").read_text(encoding="utf-8"))
        settings = Settings(Path(config_path), schema, file_storage_root=tmp_path / "uploads")
        app = create_app(settings)
        app.state.outbox = []
        app.state.auth_service.notifications.send = lambda email, subject, body: app.state.outbox.append((email, subject, body))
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
