from app.modules.conferences.schemas import ConferenceCreate
from test_auth import TestEnvironment, environment, login, ORIGIN


def full_timeline() -> dict[str, str]:
    """生成完整时间样例，包含两处允许相同的阶段衔接。"""
    return {
        "submission_opens_at": "2026-11-01T08:00:00+08:00",
        "abstract_due_at": "2026-11-02T08:00:00+08:00",
        "paper_due_at": "2026-11-03T08:00:00+08:00",
        "review_starts_at": "2026-11-04T08:00:00+08:00",
        "initial_review_due_at": "2026-11-05T08:00:00+08:00",
        "rebuttal_starts_at": "2026-11-05T08:00:00+08:00",
        "rebuttal_due_at": "2026-11-06T08:00:00+08:00",
        "reassessment_due_at": "2026-11-07T08:00:00+08:00",
        "decision_publish_at": "2026-11-07T08:00:00+08:00",
        "final_due_at": "2026-11-08T08:00:00+08:00",
        "registration_opens_at": "2026-11-01T08:00:00+08:00",
        "registration_due_at": "2026-11-20T08:00:00+08:00",
        "starts_at": "2026-12-01T08:00:00+08:00",
        "ends_at": "2026-12-02T08:00:00+08:00",
    }


def prepare(environment: TestEnvironment) -> tuple[int, dict[str, str]]:
    """创建未发布会议并登录其管理员，返回编号及写请求校验头。"""
    app, client, database, user_id = environment
    conference_id = app.state.conference_service.create_conference(ConferenceCreate(name="时间线会议", admin_user_ids=[user_id]))
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET must_change_password=FALSE WHERE id=%s", (user_id,))
    session = login(client).json()
    return conference_id, {**ORIGIN, "X-CSRF-Token": session["csrf_token"]}


def test_save_clear_and_shared_version(environment: TestEnvironment) -> None:
    """验证完整保存、时区换算、重新加载、清空和跨表单版本冲突。"""
    _, client, database, _ = environment
    conference_id, headers = prepare(environment)
    details_url = f"/api/manage/conferences/{conference_id}"
    url = f"{details_url}/timeline"
    loaded = client.get(url)
    assert loaded.status_code == 200
    assert loaded.json()["submission_opens_at"] is None
    assert loaded.headers["cache-control"] == "no-store"
    headers["If-Match"] = loaded.headers["etag"]
    result = client.put(url, headers=headers, json=full_timeline())
    assert result.status_code == 200
    assert result.json()["name"] == "时间线会议"
    assert result.json()["is_published"] is False
    assert client.get(url).json() == result.json()
    # 更新时间线后，旧基本资料页面也不能覆盖共享版本
    assert client.put(details_url, headers=headers, json={"name": "旧资料"}).status_code == 409
    assert client.put(url, headers=headers, json={}).status_code == 409
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT submission_opens_at AT TIME ZONE 'UTC', name FROM conferences WHERE id=%s", (conference_id,))
            row = cursor.fetchone()
            assert row is not None
            assert row[0].isoformat() == "2026-11-01T00:00:00"
            assert row[1] == "时间线会议"
    headers["If-Match"] = result.headers["etag"]
    basic = client.put(details_url, headers=headers, json={"name": "新会议名称"})
    assert basic.status_code == 200
    assert client.put(url, headers=headers, json={}).status_code == 409
    headers["If-Match"] = basic.headers["etag"]
    cleared = client.put(url, headers=headers, json={})
    assert cleared.status_code == 200
    assert all(cleared.json()[key] is None for key in full_timeline())
    assert cleared.json()["name"] == "新会议名称"


def test_time_rules_and_input_validation(environment: TestEnvironment) -> None:
    """验证严格顺序、允许相等、隔空比较、起止时间及带时区输入。"""
    _, client, _, _ = environment
    conference_id, headers = prepare(environment)
    url = f"/api/manage/conferences/{conference_id}/timeline"
    headers["If-Match"] = client.get(url).headers["etag"]
    early = "2026-11-01T08:00:00+08:00"
    late = "2026-11-02T08:00:00+08:00"
    invalid_bodies = [
        {"submission_opens_at": early, "abstract_due_at": early},
        {"abstract_due_at": early, "paper_due_at": early},
        {"paper_due_at": early, "review_starts_at": early},
        {"review_starts_at": early, "initial_review_due_at": early},
        {"initial_review_due_at": late, "rebuttal_starts_at": early},
        {"rebuttal_starts_at": early, "rebuttal_due_at": early},
        {"rebuttal_due_at": early, "reassessment_due_at": early},
        {"reassessment_due_at": late, "decision_publish_at": early},
        {"decision_publish_at": early, "final_due_at": early},
        {"abstract_due_at": late, "final_due_at": early},
        {"initial_review_due_at": early, "reassessment_due_at": early},
        {"registration_opens_at": late, "registration_due_at": early},
        {"starts_at": early, "ends_at": early},
        # 文本上的小时不同，但代表同一时刻，应拒绝严格递增
        {"submission_opens_at": early, "abstract_due_at": "2026-11-01T00:00:00Z"},
    ]
    for body in invalid_bodies:
        result = client.put(url, headers=headers, json=body)
        assert result.status_code == 422, body
        assert result.json()["code"] == "INVALID_TIMELINE"
    for invalid_input in [{"starts_at": "2026-11-01T08:00:00"}, {"starts_at": "bad"}, {"is_published": True}]:
        assert client.put(url, headers=headers, json=invalid_input).status_code == 422
    assert client.get(url).headers["etag"] == headers["If-Match"]
    for body in [{}, {"ends_at": late}, {"abstract_due_at": early, "final_due_at": late},
                 {"initial_review_due_at": early, "rebuttal_starts_at": early},
                 {"reassessment_due_at": early, "decision_publish_at": early}]:
        result = client.put(url, headers=headers, json=body)
        assert result.status_code == 200, body
        headers["If-Match"] = result.headers["etag"]


def test_permissions_headers_and_published_guard(environment: TestEnvironment) -> None:
    """验证写请求保护、会议权限及已发布会议的延期范围。"""
    _, client, database, user_id = environment
    conference_id, headers = prepare(environment)
    url = f"/api/manage/conferences/{conference_id}/timeline"
    assert client.put(url, headers=headers, json={}).status_code == 422
    headers["If-Match"] = client.get(url).headers["etag"]
    assert client.put(url, headers=ORIGIN, json={}).json()["code"] == "INVALID_CSRF"
    assert client.put(url, headers={**headers, "Origin": "https://invalid.example"}, json={}).json()["code"] == "INVALID_ORIGIN"
    saved = client.put(url, headers=headers, json=full_timeline())
    assert saved.status_code == 200
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE conferences SET is_published=TRUE, published_at=clock_timestamp(), updated_at=clock_timestamp() WHERE id=%s", (conference_id,))
    headers["If-Match"] = client.get(url).headers["etag"]
    result = client.put(url, headers=headers, json={**full_timeline(), "ends_at": "2026-12-03T08:00:00+08:00"})
    assert result.status_code == 409 and result.json()["code"] == "TIMELINE_READ_ONLY"
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE conferences SET is_published=FALSE WHERE id=%s", (conference_id,))
    assert client.put(url, headers=headers, json={}).json()["code"] == "TIMELINE_READ_ONLY"
    assert client.get(url).json()["submission_opens_at"] == saved.json()["submission_opens_at"]
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM conference_admins WHERE conference_id=%s AND user_id=%s", (conference_id, user_id))
            cursor.execute("UPDATE users SET is_platform_admin=TRUE WHERE id=%s", (user_id,))
    assert client.get(url).status_code == 403
    assert client.put(url, headers=headers, json={}).status_code == 403
    client.cookies.clear()
    assert client.get(url).status_code == 401


def test_deadline_extension_and_assignment_boundary(environment: TestEnvironment) -> None:
    """发布前后的分配方案区分处理，延期只能延长且必须满足原阶段顺序。"""
    _, client, database, user_id = environment
    conference_id, headers = prepare(environment)
    url = f"/api/manage/conferences/{conference_id}/timeline"
    headers["If-Match"] = client.get(url).headers["etag"]
    assert client.put(url, headers=headers, json=full_timeline()).status_code == 200
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE conferences SET is_published=TRUE, published_at=clock_timestamp() WHERE id=%s", (conference_id,))
            cursor.execute("INSERT INTO review_assignment_plans(conference_id) VALUES (%s)", (conference_id,))
    headers["If-Match"] = client.get(url).headers["etag"]
    extended = {**full_timeline(), "abstract_due_at": "2026-11-02T12:00:00+08:00", "paper_due_at": "2026-11-03T12:00:00+08:00"}
    response = client.put(url, headers=headers, json=extended)
    assert response.status_code == 200
    assert response.json()["assignment_published"] is False
    headers["If-Match"] = response.headers["etag"]
    for value in [None, "2026-11-02T11:00:00+08:00"]:
        result = client.put(url, headers=headers, json={**extended, "abstract_due_at": value})
        assert result.status_code == 422
        assert result.json()["code"] == "DEADLINE_EXTENSION_REQUIRED"
    assert client.put(url, headers=headers, json={**extended, "abstract_due_at": extended["paper_due_at"]}).json()["code"] == "INVALID_TIMELINE"
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE review_assignment_plans SET first_published_at=clock_timestamp(), published_by=%s WHERE conference_id=%s", (user_id, conference_id))
    assert client.get(url).json()["assignment_published"] is True
    result = client.put(url, headers=headers, json={**extended, "abstract_due_at": "2026-11-02T13:00:00+08:00"})
    assert result.status_code == 409
    assert result.json()["code"] == "ASSIGNMENT_ALREADY_PUBLISHED"


def test_reopen_resets_eligibility(environment: TestEnvironment) -> None:
    """正文截止后重新开放，重置有效论文资格，保留撤稿记录。"""
    from datetime import datetime, timedelta, timezone

    _, client, database, user_id = environment
    conference_id, headers = prepare(environment)
    url = f"/api/manage/conferences/{conference_id}/timeline"
    now = datetime.now(timezone.utc)
    old = full_timeline()
    for key, days in {
        "submission_opens_at": -4, "abstract_due_at": -3, "paper_due_at": -2,
        "review_starts_at": 3, "initial_review_due_at": 4, "rebuttal_starts_at": 4,
        "rebuttal_due_at": 5, "reassessment_due_at": 6, "decision_publish_at": 6,
        "final_due_at": 7, "registration_opens_at": -4, "registration_due_at": 8,
        "starts_at": 9, "ends_at": 10,
    }.items():
        old[key] = (now + timedelta(days=days)).isoformat()
    headers["If-Match"] = client.get(url).headers["etag"]
    assert client.put(url, headers=headers, json=old).status_code == 200
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE conferences SET is_published=TRUE, published_at=clock_timestamp() WHERE id=%s", (conference_id,))
            for number in range(2):
                cursor.execute("""INSERT INTO papers(paper_number,conference_id,submitter_id,title_zh,title_en,abstract_zh,abstract_en,paper_type,eligibility,eligibility_checked_at)
                    VALUES (%s,%s,%s,'论文','Paper','摘要','Abstract','research','ineligible',clock_timestamp())""", (f"REOPEN{number}", conference_id, user_id))
            cursor.execute("UPDATE papers SET withdrawn_at=clock_timestamp(), withdrawal_reason='撤稿' WHERE paper_number='REOPEN1'")
    headers["If-Match"] = client.get(url).headers["etag"]
    new = {**old, "abstract_due_at": (now + timedelta(days=1)).isoformat(), "paper_due_at": (now + timedelta(days=2)).isoformat()}
    assert client.put(url, headers=headers, json=new).status_code == 200
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT paper_number, eligibility, eligibility_checked_at IS NULL FROM papers ORDER BY paper_number")
            assert cursor.fetchall() == [("REOPEN0", "pending", True), ("REOPEN1", "ineligible", False)]
