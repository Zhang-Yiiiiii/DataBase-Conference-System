from test_auth import TestEnvironment, environment, login


URL = "/api/platform/users"


def test_search_route_permissions(environment: TestEnvironment) -> None:
    """检查登录、首次改密和平台管理员权限，撤销权限后立即禁止访问。"""
    _, client, database, user_id = environment
    assert client.get(URL).status_code == 401
    signed_in = login(client)
    assert signed_in.status_code == 200
    assert signed_in.json()["is_platform_admin"] is False
    assert client.get(URL).json()["code"] == "INITIAL_PASSWORD_REQUIRED"
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET must_change_password = FALSE WHERE id = %s", (user_id,))
    denied = client.get(URL)
    assert denied.status_code == 403
    assert denied.json()["code"] == "PLATFORM_ADMIN_REQUIRED"
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET is_platform_admin = TRUE WHERE id = %s", (user_id,))
    assert client.get(URL).status_code == 200
    assert client.get("/api/auth/session").json()["is_platform_admin"] is True
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET is_platform_admin = FALSE WHERE id = %s", (user_id,))
    assert client.get(URL).status_code == 403
    assert client.get("/api/auth/session").json()["is_platform_admin"] is False


def test_search_route_pagination(environment: TestEnvironment) -> None:
    """验证查询参数传递、分页响应字段和非法参数检查。"""
    _, client, database, user_id = environment
    ids: list[str] = []
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET must_change_password = FALSE, is_platform_admin = TRUE WHERE id = %s", (user_id,))
            for email, name in [
                ("first@example.com", "Zhang 三"),
                ("zhang@example.com", None),
                ("last@example.com", "Zhang 四"),
            ]:
                cursor.execute(
                    "INSERT INTO users (email, password_hash, name) VALUES (%s, %s, %s) RETURNING id",
                    (email, "unused-test-hash", name),
                )
                row = cursor.fetchone()
                assert row is not None
                ids.append(str(row[0]))
    assert login(client).status_code == 200
    first = client.get(URL, params={"q": " ZHANG ", "page": 1, "page_size": 2})
    assert first.status_code == 200
    assert first.headers["cache-control"] == "no-store"
    body = first.json()
    assert set(body) == {"items", "total", "page", "page_size"}
    assert (body["total"], body["page"], body["page_size"]) == (3, 1, 2)
    assert [item["id"] for item in body["items"]] == ids[:2]
    assert all(set(item) == {"id", "email", "name"} for item in body["items"])
    assert body["items"][1]["name"] is None
    second = client.get(URL, params={"q": "zhang", "page": 2, "page_size": 2}).json()
    assert [item["id"] for item in second["items"]] == ids[2:]
    assert second["total"] == 3
    beyond = client.get(URL, params={"q": "zhang", "page": 3, "page_size": 2}).json()
    assert beyond["items"] == [] and beyond["total"] == 3
    defaults = client.get(URL).json()
    assert (defaults["total"], defaults["page"], defaults["page_size"]) == (4, 1, 20)
    missing = client.get(URL, params={"q": "不存在"}).json()
    assert missing["items"] == [] and missing["total"] == 0
    for query in ["page=0", "page=abc", "page_size=0", "page_size=101"]:
        assert client.get(f"{URL}?{query}").status_code == 422
