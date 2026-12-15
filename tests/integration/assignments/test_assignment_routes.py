from fastapi.testclient import TestClient

from tests.helpers.assignment_service import prepare
from tests.helpers.auth import ORIGIN, TestEnvironment
from tests.helpers.paper_lifecycle import expire


def test_plan_routes(environment: TestEnvironment) -> None:
    """管理接口返回字符串编号和显示资料；生成需要截止、来源、CSRF及版本。"""
    _, client, database, operator = environment
    cid, _, reviewers = prepare(environment)
    url = f'/api/manage/conferences/{cid}/assignment-plan'
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token']}
    initial = client.get(url)
    assert initial.status_code == 200 and not initial.json()['can_generate']
    assert initial.headers['cache-control'] == 'no-store'
    assert client.post(url+'/generate', headers={**headers, 'If-Match': initial.headers['etag']}, json={}).status_code == 409
    expire(environment, cid)
    loaded = client.get(url)
    assert loaded.json()['eligible_paper_count'] == 1 and loaded.json()['shortages'][0]['paper_title']
    assert client.post(url+'/generate', headers=ORIGIN, json={}).status_code == 403
    assert client.post(url+'/generate', headers=headers, json={}).status_code == 422
    write_headers = {**headers, 'If-Match': loaded.headers['etag']}
    assert client.post(url+'/generate', headers=write_headers, json={'tasks': []}).status_code == 422
    saved = client.post(url+'/generate', headers=write_headers, json={})
    assert saved.status_code == 200, saved.text
    data = saved.json()
    assert data['conference_id'] == str(cid) and data['plan_exists']
    assert len(data['tasks']) == 2 and not data['shortages']
    assert {task['reviewer_id'] for task in data['tasks']} == set(map(str, reviewers))
    assert all(isinstance(task['id'], str) and task['paper_number'] and task['reviewer_email'] and task['published_at'] is None for task in data['tasks'])
    assert client.get(url).json() == data
    assert client.post(url+'/generate', headers=write_headers, json={}).status_code == 409
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE review_tasks SET published_at=clock_timestamp() WHERE id=%s', (data['tasks'][0]['id'],))
    fixed = client.get(url)
    regenerated = client.post(url+'/generate', headers={**headers, 'If-Match': fixed.headers['etag']}, json={})
    assert regenerated.status_code == 200
    assert any(task['id'] == data['tasks'][0]['id'] and task['published_at'] for task in regenerated.json()['tasks'])


def test_non_admin_and_visitors(environment: TestEnvironment) -> None:
    """非本会议管理员不能读取包含专家身份的方案，也不能生成。"""
    app, client, database, user_id = environment
    cid, _, _ = prepare(environment)
    url = f'/api/manage/conferences/{cid}/assignment-plan'
    with TestClient(app) as visitor:
        assert visitor.get(url).status_code == 401
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM conference_admins WHERE conference_id=%s AND user_id=%s', (cid, user_id))
    assert client.get(url).status_code == 403
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token'], 'If-Match': '"old"'}
    assert client.post(url+'/generate', headers=headers, json={}).status_code == 403
