import pytest

from app.core.errors import BusinessError
from test_auth import TestEnvironment, environment, login

URL = "/api/me/conferences"


def test_managed_conference_scope_and_pagination(environment: TestEnvironment) -> None:
    """验证普通会议管理员的查询范围、多管理员去重、分页和撤销关系后的结果。"""
    _, client, database, user_id = environment
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET must_change_password=FALSE WHERE id=%s", (user_id,))
            cursor.execute("INSERT INTO users(email,password_hash) VALUES (%s,%s) RETURNING id", ("other@example.com", "unused"))
            row = cursor.fetchone()
            assert row is not None
            other_id = row[0]
            ids: list[str] = []
            for number in range(3):
                cursor.execute("INSERT INTO conferences(name) VALUES (%s) RETURNING id", (f"会议{number}",))
                row = cursor.fetchone()
                assert row is not None
                conference_id = row[0]
                cursor.execute("INSERT INTO conference_admins(conference_id,user_id) VALUES (%s,%s)", (conference_id, other_id))
                if number < 2:
                    ids.append(str(conference_id))
                    cursor.execute("INSERT INTO conference_admins(conference_id,user_id) VALUES (%s,%s)", (conference_id, user_id))
    assert login(client).status_code == 200
    response = client.get(URL, params={"page_size": 1, "user_id": other_id})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert (body["total"], body["page"], body["page_size"]) == (2, 1, 1)
    assert body["items"] == [{"id": ids[1], "name": "会议1", "is_published": False}]
    second = client.get(URL, params={"page_size": 1, "page": 2}).json()
    assert [item["id"] for item in second["items"]] == ids[:1]
    beyond = client.get(URL, params={"page_size": 1, "page": 3}).json()
    assert beyond["items"] == [] and beyond["total"] == 2
    defaults = client.get(URL).json()
    assert (defaults["page"], defaults["page_size"]) == (1, 20)
    # 平台身份不自动扩大“我负责”的范围，关系移除后列表立即变化
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET is_platform_admin=TRUE WHERE id=%s", (user_id,))
            cursor.execute("DELETE FROM conference_admins WHERE user_id=%s", (user_id,))
    assert client.get(URL).json()["items"] == []
    assert client.get(URL).json()["total"] == 0


def test_managed_conference_validation(environment: TestEnvironment) -> None:
    """验证登录要求、首次改密限制及分页边界。"""
    app, client, database, user_id = environment
    assert client.get(URL).status_code == 401
    assert login(client).status_code == 200
    assert client.get(URL).json()["code"] == "INITIAL_PASSWORD_REQUIRED"
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET must_change_password=FALSE WHERE id=%s", (user_id,))
    for query in ["page=0", "page=abc", "page_size=0", "page_size=101"]:
        assert client.get(f"{URL}?{query}").status_code == 422
    assert client.get(URL, params={"page_size": 100}).status_code == 200
    for page, page_size in [(0, 20), (1, 0), (1, 101)]:
        with pytest.raises(BusinessError):
            app.state.conference_service.list_managed(user_id, page, page_size)
