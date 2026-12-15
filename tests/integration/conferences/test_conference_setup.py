from typing import Annotated

from fastapi import Depends

from app.modules.auth.dependencies import get_platform_admin
from app.modules.auth.types import SessionUser
from tests.helpers.auth import TestEnvironment, login


def test_platform_permission_uses_current_database_role(environment: TestEnvironment) -> None:
    """通过临时测试路由检查登录、首次改密及数据库角色变更。"""
    app, client, database, user_id = environment

    @app.get("/test/platform-permission")
    def protected(user: Annotated[SessionUser, Depends(get_platform_admin)]) -> dict[str, str]:
        return {"user_id": str(user["id"])}

    assert client.get("/test/platform-permission").status_code == 401
    assert login(client).status_code == 200
    assert client.get("/test/platform-permission").json()["code"] == "INITIAL_PASSWORD_REQUIRED"
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET must_change_password = FALSE WHERE id = %s", (user_id,))
    assert client.get("/test/platform-permission").json()["code"] == "PLATFORM_ADMIN_REQUIRED"
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET is_platform_admin = TRUE WHERE id = %s", (user_id,))
    assert client.get("/test/platform-permission").json() == {"user_id": str(user_id)}
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET is_platform_admin = FALSE WHERE id = %s", (user_id,))
    assert client.get("/test/platform-permission").status_code == 403
