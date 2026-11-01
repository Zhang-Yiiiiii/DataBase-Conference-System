from app.modules.conferences.schemas import ConferenceCreate
from test_auth import TestEnvironment, environment, login, ORIGIN


def test_details_save_and_version(environment: TestEnvironment) -> None:
    """验证基本资料保存、空白整理、旧版本拒绝及数据库持久化。"""
    app, client, database, user_id = environment
    conference_id = app.state.conference_service.create_conference(ConferenceCreate(name="原会议", admin_user_ids=[user_id]))
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET must_change_password=FALSE WHERE id=%s", (user_id,))
    session = login(client).json()
    url = f"/api/manage/conferences/{conference_id}"
    detail = client.get(url)
    assert detail.status_code == 200
    assert detail.json()["id"] == str(conference_id)
    assert detail.headers["cache-control"] == "no-store"
    headers = {**ORIGIN, "X-CSRF-Token": session["csrf_token"], "If-Match": detail.headers["etag"]}
    body = {"name": " 新会议 ", "introduction": " 介绍 ", "call_for_papers": " 数据库 ",
            "writing_requirements": " PDF ", "venue": " 广州 ", "accommodation_info": "   ",
            "transport_info": " 地铁 "}
    saved = client.put(url, headers=headers, json=body)
    assert saved.status_code == 200
    assert saved.json()["name"] == "新会议"
    assert saved.json()["accommodation_info"] is None
    assert saved.json()["venue"] == "广州"
    assert saved.json()["is_published"] is False
    assert saved.headers["etag"] != detail.headers["etag"]
    conflict = client.put(url, headers=headers, json={**body, "name": "旧页面覆盖"})
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "CONFERENCE_CONFLICT"
    assert client.get(url).json() == saved.json()
    headers["If-Match"] = saved.headers["etag"]
    for invalid in [{**body, "name": " "}, {**body, "name": "会" * 201},
                    {**body, "venue": "地" * 167}, {**body, "is_published": True}]:
        assert client.put(url, headers=headers, json=invalid).status_code == 422
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT name, introduction, call_for_papers, writing_requirements, venue, accommodation_info, transport_info FROM conferences WHERE id=%s", (conference_id,))
            assert cursor.fetchone() == ("新会议", "介绍", "数据库", "PDF", "广州", None, "地铁")


def test_details_permissions_and_request_headers(environment: TestEnvironment) -> None:
    """平台身份不能替代会议身份，读写都检查权限，更新需要来源、CSRF及版本。"""
    app, client, database, user_id = environment
    conference_id = app.state.conference_service.create_conference(ConferenceCreate(name="权限会议", admin_user_ids=[user_id]))
    url = f"/api/manage/conferences/{conference_id}"
    assert client.get(url).status_code == 401
    session = login(client).json()
    assert client.get(url).status_code == 403
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET must_change_password=FALSE, is_platform_admin=TRUE WHERE id=%s", (user_id,))
    etag = client.get(url).headers["etag"]
    headers = {**ORIGIN, "X-CSRF-Token": session["csrf_token"], "If-Match": etag}
    assert client.put(url, json={"name": "测试"}).status_code == 403
    assert client.put(url, headers={**ORIGIN, "If-Match": etag}, json={"name": "测试"}).json()["code"] == "INVALID_CSRF"
    assert client.put(url, headers={**ORIGIN, "X-CSRF-Token": session["csrf_token"]}, json={"name": "测试"}).status_code == 422
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM conference_admins WHERE conference_id=%s AND user_id=%s", (conference_id, user_id))
    assert client.get(url).json()["code"] == "CONFERENCE_ADMIN_REQUIRED"
    assert client.put(url, headers=headers, json={"name": "越权修改"}).status_code == 403
    assert client.get("/api/manage/conferences/9223372036854775807").status_code == 403
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT name FROM conferences WHERE id=%s", (conference_id,))
            assert cursor.fetchone() == ("权限会议",)
