from test_auth import TestEnvironment, environment, login, ORIGIN


URL = "/api/platform/conferences"


def test_create_route_permissions(environment: TestEnvironment) -> None:
    """验证首次改密、平台权限、来源和CSRF检查，拒绝请求不写入数据。"""
    _, client, database, user_id = environment
    body = {"name": "权限验证会议", "admin_user_ids": [str(user_id)]}
    assert client.post(URL, headers=ORIGIN, json=body).status_code == 403
    response = login(client)
    headers = {**ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}
    assert client.post(URL, headers=headers, json=body).json()["code"] == "INITIAL_PASSWORD_REQUIRED"
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET must_change_password = FALSE WHERE id = %s", (user_id,))
    denied = client.post(URL, headers=headers, json=body)
    assert denied.status_code == 403
    assert denied.json()["code"] == "PLATFORM_ADMIN_REQUIRED"
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET is_platform_admin = TRUE WHERE id = %s", (user_id,))
    assert client.post(URL, headers=ORIGIN, json=body).json()["code"] == "INVALID_CSRF"
    assert client.post(URL, headers={**headers, "Origin": "https://invalid.example"}, json=body).json()["code"] == "INVALID_ORIGIN"
    assert client.post(URL, headers={**headers, "Content-Type": "text/plain"}, content="{}").status_code == 415
    client.cookies.clear()
    assert client.post(URL, headers=headers, json=body).status_code == 403
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM conferences")
            assert cursor.fetchone() == (0,)


def test_create_route_data_and_rollback(environment: TestEnvironment) -> None:
    """通过正式接口创建会议，验证响应、关联记录及错误请求回滚。"""
    _, client, database, user_id = environment
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET must_change_password = FALSE, is_platform_admin = TRUE WHERE id = %s", (user_id,))
            cursor.execute("INSERT INTO users (email, password_hash) VALUES (%s, %s) RETURNING id",
                           ("conference-admin@example.com", "unused-test-hash"))
            row = cursor.fetchone()
            assert row is not None
            second_id = int(row[0])
    response = login(client)
    headers = {**ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]}
    body = {"name": "会" * 200, "admin_user_ids": [str(user_id), str(second_id)]}
    created = client.post(URL, headers=headers, json=body)
    assert created.status_code == 201
    assert created.headers["cache-control"] == "no-store"
    assert set(created.json()) == {"id"}
    assert isinstance(created.json()["id"], str)
    conference_id = int(created.json()["id"])
    for invalid in [
        {**body, "admin_user_ids": []},
        {**body, "admin_user_ids": [user_id, user_id]},
        {**body, "name": "会" * 201},
        {**body, "is_published": True},
    ]:
        assert client.post(URL, headers=headers, json=invalid).status_code == 422
    missing = client.post(URL, headers=headers, json={**body, "admin_user_ids": [user_id, 9223372036854775807]})
    assert missing.status_code == 422
    assert missing.json()["code"] == "ADMIN_USER_NOT_FOUND"
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT id, name, is_published FROM conferences")
            assert cursor.fetchall() == [(conference_id, body["name"], False)]
            cursor.execute("SELECT user_id FROM conference_admins WHERE conference_id = %s ORDER BY user_id", (conference_id,))
            assert cursor.fetchall() == [(value,) for value in sorted([user_id, second_id])]
