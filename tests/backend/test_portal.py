from app.modules.conferences.schemas import ConferenceCreate
from test_auth import TestEnvironment, environment
from test_conference_timeline import prepare, full_timeline


def prepare_publication(environment: TestEnvironment) -> tuple[int, dict[str, str], str]:
    """填好基本资料、时间和主办单位，返回可发布的会议及请求头、单位编号。"""
    _, client, _, _ = environment
    conference_id, headers = prepare(environment)
    base = f"/api/manage/conferences/{conference_id}"
    headers["If-Match"] = client.get(base).headers["etag"]
    result = client.put(base, headers=headers, json={
        "name": "公开会议", "introduction": "会议介绍", "call_for_papers": "征文主题",
        "writing_requirements": "写作要求", "venue": "广州",
    })
    assert result.status_code == 200
    headers["If-Match"] = result.headers["etag"]
    result = client.put(base + "/timeline", headers=headers, json=full_timeline())
    assert result.status_code == 200
    headers["If-Match"] = result.headers["etag"]
    result = client.post(base + "/organizations", headers=headers, json={
        "name": "测试大学", "organization_type": "host", "website_url": "https://example.com",
    })
    assert result.status_code == 201
    headers["If-Match"] = result.headers["etag"]
    return conference_id, headers, result.json()["items"][0]["id"]


def test_publish_unpublish_public_visibility(environment: TestEnvironment) -> None:
    """发布前访客不可见，下架立即隐藏，重新发布保留首次发布时间及管理权限。"""
    _, client, database, user_id = environment
    conference_id, headers, organization_id = prepare_publication(environment)
    base = f"/api/manage/conferences/{conference_id}"
    public_url = f"/api/conferences/{conference_id}"
    assert client.get(public_url).status_code == 404
    assert client.get("/api/conferences").json()["total"] == 0
    check = client.get(base + "/publication")
    assert check.json()["missing_fields"] == []
    assert client.post(base + "/publication", json={"is_published": True}).status_code == 403
    published = client.post(base + "/publication", headers=headers, json={"is_published": True})
    assert published.status_code == 200
    assert published.json()["is_published"] is True
    first_published = published.json()["published_at"]
    assert first_published is not None
    assert client.post(base + "/publication", headers=headers, json={"is_published": False}).status_code == 409
    headers["If-Match"] = published.headers["etag"]
    visible = client.get(public_url)
    assert visible.status_code == 200
    assert visible.headers["cache-control"] == "no-store"
    body = visible.json()
    assert body["organizations"][0]["id"] == organization_id
    # 首页使用列表中的时间判断征稿窗口，日期应与公开详情一致。
    summary = client.get("/api/conferences").json()["items"][0]
    for field in ("submission_opens_at", "abstract_due_at", "paper_due_at"):
        assert summary[field] == body[field]
    assert not {"assignment_published", "updated_at", "published_at", "admin_user_ids"} & body.keys()
    assert client.get("/api/conferences?page_size=1").json()["total"] == 1
    assert client.get("/api/conferences?page_size=1&page=2").json()["items"] == []
    assert client.get("/api/conferences?page=0").status_code == 422
    assert client.put(base, headers=headers, json={"name": "清空必填"}).status_code == 422
    assert client.request("DELETE", base + f"/organizations/{organization_id}", headers=headers, json={}).status_code == 422
    hidden = client.post(base + "/publication", headers=headers, json={"is_published": False})
    assert hidden.status_code == 200
    assert hidden.json()["published_at"] == first_published
    assert client.get(public_url).status_code == 404
    assert client.get("/api/conferences").json()["items"] == []
    assert client.get(base).status_code == 200
    headers["If-Match"] = hidden.headers["etag"]
    republished = client.post(base + "/publication", headers=headers, json={"is_published": True})
    assert republished.status_code == 200
    assert republished.json()["published_at"] == first_published
    # 清除会话后仍能访问公开内容，管理接口继续要求登录
    client.cookies.clear()
    assert client.get(public_url).status_code == 200
    assert client.get(base + "/organizations").status_code == 401
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM conference_admins WHERE conference_id=%s AND user_id=%s", (conference_id, user_id))
            assert cursor.fetchone() == (1,)


def test_incomplete_publication_and_authorization(environment: TestEnvironment) -> None:
    """缺少内容不能发布，未关联用户即使有平台身份也不能发布或管理单位。"""
    _, client, database, user_id = environment
    conference_id, headers = prepare(environment)
    base = f"/api/manage/conferences/{conference_id}"
    check = client.get(base + "/publication")
    missing = check.json()["missing_fields"]
    assert {"会议介绍", "会议地点", "主办单位", "摘要截止", "会议结束"}.issubset(missing)
    headers["If-Match"] = check.headers["etag"]
    denied = client.post(base + "/publication", headers=headers, json={"is_published": True})
    assert denied.status_code == 422 and denied.json()["code"] == "CONFERENCE_INCOMPLETE"
    assert client.get(base).json()["is_published"] is False
    assert client.post(base + "/publication", headers=headers, json={"is_published": "true"}).status_code == 422
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET is_platform_admin=TRUE WHERE id=%s", (user_id,))
            cursor.execute("DELETE FROM conference_admins WHERE conference_id=%s", (conference_id,))
    assert client.get(base + "/publication").status_code == 403
    assert client.post(base + "/publication", headers=headers, json={"is_published": True}).status_code == 403
    assert client.get(base + "/organizations").status_code == 403
    assert client.post(base + "/organizations", headers=headers, json={"name": "越权", "organization_type": "host"}).status_code == 403


def test_organizations_scope_validation_and_versions(environment: TestEnvironment) -> None:
    """单位支持增改删；拒绝跨会议编号、危险链接和旧版本，公开更新即刻生效。"""
    app, client, _, user_id = environment
    conference_id, headers, organization_id = prepare_publication(environment)
    base = f"/api/manage/conferences/{conference_id}"
    second_id = app.state.conference_service.create_conference(ConferenceCreate(name="第二会议", admin_user_ids=[user_id]))
    other = f"/api/manage/conferences/{second_id}/organizations"
    other_headers = {**headers, "If-Match": client.get(other).headers["etag"]}
    body = {"name": "其他单位", "organization_type": "co_host"}
    assert client.put(other + f"/{organization_id}", headers=other_headers, json=body).status_code == 404
    assert client.request("DELETE", other + f"/{organization_id}", headers=other_headers, json={}).status_code == 404
    for invalid in [{**body, "website_url": "javascript:alert(1)"}, {**body, "name": " "},
                    {**body, "organization_type": "admin"}, {**body, "display_order": -1}]:
        assert client.post(base + "/organizations", headers=headers, json=invalid).status_code == 422
    added = client.post(base + "/organizations", headers=headers, json={**body, "display_order": 1})
    assert added.status_code == 201
    assert client.put(base + f"/organizations/{organization_id}", headers=headers, json=body).status_code == 409
    headers["If-Match"] = added.headers["etag"]
    published = client.post(base + "/publication", headers=headers, json={"is_published": True})
    assert published.status_code == 200
    headers["If-Match"] = published.headers["etag"]
    updated = client.put(base + f"/organizations/{organization_id}", headers=headers,
                         json={"name": "新主办单位", "organization_type": "host", "website_url": "https://example.com/new"})
    assert updated.status_code == 200
    assert client.get(f"/api/conferences/{conference_id}").json()["organizations"][0]["name"] == "新主办单位"
    headers["If-Match"] = updated.headers["etag"]
    cohost_id = updated.json()["items"][1]["id"]
    deleted = client.request("DELETE", base + f"/organizations/{cohost_id}", headers=headers, json={})
    assert deleted.status_code == 200
    assert len(deleted.json()["items"]) == 1
