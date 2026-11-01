from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError
from psycopg2.extensions import connection as DatabaseConnection

from app.core.errors import BusinessError
from app.modules.reviewers.schemas import ReviewerProfileUpdate, ReviewerKeyword
from app.modules.conferences.schemas import ConferenceCreate
from test_auth import TestEnvironment, environment, ORIGIN
from test_paper_registration import ready
from test_reviewers import form


def payload(capacity: int = 3) -> ReviewerProfileUpdate:
    """生成一个中英文成对领域词的会议资料。"""
    return ReviewerProfileUpdate(review_capacity=capacity, keywords=[ReviewerKeyword(keyword_zh='数据库', keyword_en=' Database ')])


def setup_profile(environment: TestEnvironment) -> tuple[int, dict[str, str]]:
    """将当前账号加入本会议审稿人，返回会议及写请求校验头。"""
    app, client, _, user_id = environment
    conference_id, _ = ready(environment)
    app.state.reviewer_service.add(conference_id, user_id, form('learner@example.com'))
    loaded = client.get(f'/api/conferences/{conference_id}/me/reviewer')
    assert loaded.status_code == 200
    return conference_id, {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token'], 'If-Match': loaded.headers['etag']}


def test_profile_routes_and_conference_isolation(environment: TestEnvironment) -> None:
    """本人保存后管理员读取相同资料，其他会议独立，旧版本不能覆盖新内容。"""
    app, client, database, user_id = environment
    conference_id, headers = setup_profile(environment)
    url = f'/api/conferences/{conference_id}/me/reviewer'
    assert client.put(url, headers=ORIGIN, json=payload().model_dump()).status_code == 403
    assert client.put(url, headers=headers, json={**payload().model_dump(), 'user_id': user_id}).status_code == 422
    saved = client.put(url, headers=headers, json=payload().model_dump())
    assert saved.status_code == 200, saved.text
    assert saved.json()['keywords'][0]['keyword_en'] == 'Database'
    assert saved.json()['remaining_capacity'] == 3
    assert client.put(url, headers=headers, json=payload(4).model_dump()).status_code == 409
    assert client.get(f'/api/manage/conferences/{conference_id}/reviewers/{user_id}').json() == saved.json()
    other = app.state.conference_service.create_conference(ConferenceCreate(name='其他会议', admin_user_ids=[user_id]))
    assert client.get(f'/api/conferences/{other}/me/reviewer').status_code == 404
    app.state.reviewer_service.add(other, user_id, form('learner@example.com'))
    assert client.get(f'/api/conferences/{other}/me/reviewer').json()['keywords'] == []
    page = client.get('/api/me/reviewer-conferences?page_size=1').json()
    assert page['total'] == 2 and len(page['items']) == 1
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT normalized_en FROM reviewer_keywords WHERE conference_id=%s', (conference_id,))
            assert cursor.fetchone() == ('database',)
    with pytest.raises(BusinessError) as denied:
        app.state.reviewer_service.profile(conference_id, user_id, user_id+100)
    assert denied.value.status_code == 403


def test_capacity_counts_unpublished_tasks_and_withdrawal(environment: TestEnvironment) -> None:
    """待发布任务也占容量；论文撤稿后释放容量，保留历史任务。"""
    app, client, database, user_id = environment
    conference_id, data = ready(environment)
    app.state.reviewer_service.add(conference_id, user_id, form('learner@example.com'))
    paper = app.state.paper_service.register(conference_id, user_id, data)
    # 用独立作者账号满足未来分配要求，本测试只验证既有任务的容量统计。
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO users(email,password_hash) VALUES ('author@example.com','test-hash') RETURNING id")
            author = cursor.fetchone()
            assert author is not None
            cursor.execute('UPDATE papers SET submitter_id=%s WHERE id=%s', (author[0], paper.id))
            cursor.execute("UPDATE paper_authors SET user_id=%s,email='author@example.com' WHERE paper_id=%s", (author[0], paper.id))
            cursor.execute('INSERT INTO review_assignment_plans(conference_id) VALUES (%s)', (conference_id,))
            cursor.execute("INSERT INTO review_tasks(conference_id,paper_id,reviewer_id,anonymous_code,assignment_source) VALUES (%s,%s,%s,'R1','auto')", (conference_id, paper.id, user_id))
    url = f'/api/conferences/{conference_id}/me/reviewer'
    loaded = client.get(url)
    assert loaded.json()['assigned_count'] == 1
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token'], 'If-Match': loaded.headers['etag']}
    assert client.put(url, headers=headers, json=payload(0).model_dump()).status_code == 409
    saved = client.put(url, headers=headers, json=payload(1).model_dump())
    assert saved.status_code == 200 and saved.json()['remaining_capacity'] == 0
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET withdrawn_at=clock_timestamp(),withdrawal_reason='测试' WHERE id=%s", (paper.id,))
    lowered = client.put(url, headers={**headers, 'If-Match': saved.headers['etag']}, json=payload(0).model_dump())
    assert lowered.status_code == 200 and lowered.json()['assigned_count'] == 0


def test_update_rollback_and_concurrent_versions(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    """容量和领域同时回滚；两个页面使用同一版本时最多一个写入成功。"""
    app, _, _, user_id = environment
    conference_id, headers = setup_profile(environment)
    service = app.state.reviewer_service
    original = service.repository.update_profile

    def fail(connection: DatabaseConnection, conference_id: int, user_id: int, data: ReviewerProfileUpdate) -> None:
        original(connection, conference_id, user_id, data)
        raise RuntimeError('模拟提交前失败')

    monkeypatch.setattr(service.repository, 'update_profile', fail)
    with pytest.raises(RuntimeError):
        service.update_profile(conference_id, user_id, payload(), headers['If-Match'])
    assert service.profile(conference_id, user_id).review_capacity == 0
    assert service.profile(conference_id, user_id).keywords == []
    monkeypatch.setattr(service.repository, 'update_profile', original)

    def save(capacity: int) -> str:
        try:
            service.update_profile(conference_id, user_id, payload(capacity), headers['If-Match'])
            return 'saved'
        except BusinessError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save, [3, 4])) == ['REVIEWER_CONFLICT', 'saved']


@pytest.mark.parametrize('data', [
    {'review_capacity': -1, 'keywords': []},
    {'review_capacity': 1.5, 'keywords': []},
    {'review_capacity': 1, 'keywords': [{'keyword_zh': '数据库', 'keyword_en': 'SQL'}, {'keyword_zh': '查询', 'keyword_en': ' sql '}]},
    {'review_capacity': 1, 'keywords': [{'keyword_zh': '中' * 34, 'keyword_en': 'SQL'}]},
    {'review_capacity': 1, 'keywords': [{'keyword_zh': '领域', 'keyword_en': str(i)} for i in range(101)]},
])
def test_invalid_profiles(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ReviewerProfileUpdate.model_validate(data)
