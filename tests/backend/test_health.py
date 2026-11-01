from collections.abc import Iterator
from pathlib import Path
from typing import cast
from psycopg2.extensions import connection as DatabaseConnection
from app.core.database import Database
from contextlib import contextmanager

import psycopg2
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.modules.health.service import HealthService


def test_missing_config_returns_503(tmp_path: Path) -> None:
    app = create_app(Settings(tmp_path / "missing.json"))
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": "unavailable"}
    assert str(tmp_path) not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_connection_error_does_not_expose_credentials() -> None:
    class FailingDatabase:
        @contextmanager
        def transaction(self) -> Iterator[DatabaseConnection]:
            raise psycopg2.OperationalError("password=secret host=private-host")
            yield

    app = create_app()
    app.state.health_service = HealthService(cast(Database, FailingDatabase()))
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 503
    assert "secret" not in response.text
    assert "private-host" not in response.text
