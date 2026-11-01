import pytest
from fastapi.testclient import TestClient
from psycopg2.extensions import connection as DatabaseConnection

from app.core.errors import BusinessError
from test_auth import TestEnvironment, environment, ORIGIN, OLD
from test_assignment_service import prepare
from test_paper_lifecycle import expire


def setup(environment: TestEnvironment) -> tuple[int, int, list[int], dict[str, str]]:
    app, client, _, user_id = environment
    cid, pid, reviewers = prepare(environment)
    expire(environment, cid)
    plan = app.state.assignment_service.get_plan(cid, user_id)
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token'], 'If-Match': plan.etag}
    return cid, pid, reviewers, headers


def test_manual_cross_topic_remove_and_guards(environment: TestEnvironment) -> None:
    """人工允许跨领域，必须有原因且不能重复、越权或给作者本人。"""
    app, client, database, operator = environment
    cid, pid, reviewers, _ = setup(environment)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM reviewer_keywords WHERE conference_id=%s AND reviewer_id=%s', (cid, reviewers[0]))
    url = f'/api/manage/conferences/{cid}/assignment-plan'
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token'], 'If-Match': client.get(url).headers['etag']}
    payload = {'paper_id': str(pid), 'reviewer_id': str(reviewers[0]), 'assignment_note': '相关研究经历适合该论文'}
    assert client.post(url+'/tasks', headers=ORIGIN, json=payload).status_code == 403
    assert client.post(url+'/tasks', headers=headers, json={**payload, 'assignment_note': '  '}).status_code == 422
    added = client.post(url+'/tasks', headers=headers, json=payload)
    assert added.status_code == 201, added.text
    task = added.json()['tasks'][0]
    assert task['assignment_source'] == 'manual' and task['assignment_note'] == payload['assignment_note']
    headers['If-Match'] = added.headers['etag']
    assert client.post(url+'/tasks', headers=headers, json=payload).status_code == 409
    removed = client.request('DELETE', url+f"/tasks/{task['id']}", headers=headers, json={})
    assert removed.status_code == 200 and not removed.json()['tasks']
    assert removed.json()['reviewers'][0]['assigned_count'] == 0
    with pytest.raises(BusinessError) as denied:
        app.state.assignment_service.add_task(cid, reviewers[0], pid, reviewers[1], '测试', removed.headers['etag'])
    assert denied.value.status_code == 403


def test_publish_shortage_repeat_and_supplement(environment: TestEnvironment) -> None:
    """缺额可发布，重复发布不改时间，后补任务单独发布，原任务固定。"""
    app, client, database, operator = environment
    cid, pid, reviewers, headers = setup(environment)
    service = app.state.assignment_service
    first = service.add_task(cid, operator, pid, reviewers[0], '人工选择', headers['If-Match'])
    url = f'/api/manage/conferences/{cid}/assignment-plan'
    published = client.post(url+'/publish', headers={**headers, 'If-Match': first.etag}, json={})
    assert published.status_code == 200, published.text
    body = published.json()
    assert body['warnings'] and body['tasks'][0]['published_at']
    fixed = body['tasks'][0]
    assert client.request('DELETE', url+f"/tasks/{fixed['id']}", headers={**headers, 'If-Match': published.headers['etag']}, json={}).status_code == 409
    repeated = client.post(url+'/publish', headers={**headers, 'If-Match': published.headers['etag']}, json={})
    assert repeated.json() == body and repeated.headers['etag'] == published.headers['etag']
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT first_published_at,published_by FROM review_assignment_plans WHERE conference_id=%s', (cid,))
            first_publication = cursor.fetchone()
            assert first_publication is not None and first_publication[1] == operator
    supplemented = service.add_task(cid, operator, pid, reviewers[1], '补齐缺额', published.headers['etag'])
    final = service.publish(cid, operator, supplemented.etag)
    assert len(final.tasks) == 2 and all(task.published_at for task in final.tasks) and not final.shortages
    assert final.tasks[0].id == int(fixed['id']) and final.tasks[0].published_at.isoformat() == fixed['published_at'].replace('Z', '+00:00')
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT first_published_at,published_by FROM review_assignment_plans WHERE conference_id=%s', (cid,))
            assert cursor.fetchone() == first_publication


def test_publish_rechecks_changed_keywords_and_conflicts(environment: TestEnvironment) -> None:
    """预览后关键词和回避变化时旧版本失效，加载新版本后仍须满足业务条件。"""
    app, _, database, operator = environment
    cid, pid, reviewers, headers = setup(environment)
    service = app.state.assignment_service
    generated = service.generate(cid, operator, headers['If-Match'])
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM reviewer_keywords WHERE conference_id=%s AND reviewer_id=%s', (cid, reviewers[0]))
    with pytest.raises(BusinessError) as stale:
        service.publish(cid, operator, generated.etag)
    assert stale.value.code == 'ASSIGNMENT_CONFLICT'
    with pytest.raises(BusinessError) as changed:
        service.publish(cid, operator, service.get_plan(cid, operator).etag)
    assert changed.value.code == 'ASSIGNMENT_MATCH_CHANGED'
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO paper_reviewer_conflicts(paper_id,conference_id,reviewer_id,reason,created_by) VALUES (%s,%s,%s,'回避',%s)", (pid, cid, reviewers[1], operator))
    with pytest.raises(BusinessError) as conflict:
        service.publish(cid, operator, service.get_plan(cid, operator).etag)
    assert conflict.value.code == 'ASSIGNMENT_INVALID'
    assert all(task.published_at is None for task in service.get_plan(cid, operator).tasks)


def test_publication_rollback(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    """任务和方案头发布中途失败，全部恢复未发布状态。"""
    app, _, database, operator = environment
    cid, _, _, headers = setup(environment)
    service = app.state.assignment_service
    generated = service.generate(cid, operator, headers['If-Match'])
    original = service.repository.publish_pending

    def fail(connection: DatabaseConnection, conference_id: int, operator_id: int) -> None:
        original(connection, conference_id, operator_id)
        raise RuntimeError('模拟发布失败')

    monkeypatch.setattr(service.repository, 'publish_pending', fail)
    with pytest.raises(RuntimeError):
        service.publish(cid, operator, generated.etag)
    assert service.get_plan(cid, operator) == generated
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT first_published_at,published_by FROM review_assignment_plans WHERE conference_id=%s', (cid,))
            assert cursor.fetchone() == (None, None)


def test_file_access_requires_publication_and_start(environment: TestEnvironment) -> None:
    """发布前不可读，发布后未到审稿开始仍不可读；开始后自动开放文件。"""
    app, client, database, operator = environment
    cid, pid, reviewers, headers = setup(environment)
    service = app.state.assignment_service
    generated = service.generate(cid, operator, headers['If-Match'])
    file_id = client.get(f'/api/papers/{pid}').json()['body_file_id']
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE users SET must_change_password=FALSE,password_hash=(SELECT password_hash FROM users WHERE id=%s) WHERE id=%s', (operator, reviewers[0]))
    with TestClient(app) as reviewer:
        assert reviewer.post('/api/auth/login', headers=ORIGIN, json={'email': 'a@example.com', 'password': OLD}).status_code == 200
        assert reviewer.get(f'/api/files/{file_id}/content').status_code == 403
        service.publish(cid, operator, service.get_plan(cid, operator).etag)
        assert reviewer.get(f'/api/files/{file_id}/content').status_code == 403
        with database.transaction() as connection:
            with connection.cursor() as cursor:
                cursor.execute("UPDATE conferences SET abstract_due_at=clock_timestamp()-INTERVAL '3 hours',paper_due_at=clock_timestamp()-INTERVAL '2 hours',review_starts_at=clock_timestamp()-INTERVAL '1 hour' WHERE id=%s", (cid,))
        assert reviewer.get(f'/api/files/{file_id}/content').status_code == 200
