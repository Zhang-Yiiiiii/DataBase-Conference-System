from fastapi.testclient import TestClient

from tests.helpers.auth import OLD, ORIGIN, TestEnvironment
from tests.helpers.paper_registration import ready


def test_register_and_read_routes(environment: TestEnvironment) -> None:
    """登记返回持久详情和版本，列表分页、下架后读取、逻辑删除过滤正常。"""
    _, client, database, _ = environment
    conference_id, data = ready(environment)
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token']}
    response = client.post(f'/api/conferences/{conference_id}/papers', headers=headers, json=data.model_dump())
    assert response.status_code == 201, response.text
    body = response.json()
    assert body['authors'][0]['email'] == 'learner@example.com'
    assert body['authors'][0]['affiliation_ids'] == [body['affiliations'][0]['id']]
    assert 'user_id' not in body['authors'][0]
    assert 'submitter_id' not in body
    assert body['body_file_id'] is None and body['attachment_file_ids'] == []
    assert response.headers['cache-control'] == 'no-store'
    detail = client.get(response.headers['location'])
    assert detail.status_code == 200 and detail.json() == body
    assert detail.headers['etag'] == response.headers['etag']
    second = client.post(f'/api/conferences/{conference_id}/papers', headers=headers, json=data.model_dump())
    assert second.status_code == 201
    page = client.get('/api/me/papers?page_size=1').json()
    assert page['total'] == 2 and page['items'][0]['id'] == second.json()['id']
    assert client.get('/api/me/papers?page_size=1&page=2').json()['items'][0]['id'] == body['id']
    assert client.get('/api/me/papers?page_size=1&page=3').json()['items'] == []
    assert client.get('/api/me/papers?page=0').status_code == 422
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE conferences SET is_published=FALSE WHERE id=%s', (conference_id,))
    assert client.get(response.headers['location']).status_code == 200
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE papers SET deleted_at=clock_timestamp() WHERE id=%s', (body['id'],))
    assert client.get(response.headers['location']).status_code == 404
    assert client.get('/api/me/papers').json()['total'] == 1


def test_paper_owner_isolation(environment: TestEnvironment) -> None:
    """即使其他账号是平台管理员、会议管理员和共同作者，也不能读取提交人的原稿接口。"""
    app, client, database, user_id = environment
    conference_id, data = ready(environment)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""INSERT INTO users(email,password_hash,must_change_password,is_platform_admin,email_verified_at)
                SELECT 'other@example.com',password_hash,FALSE,TRUE,clock_timestamp() FROM users WHERE id=%s RETURNING id""", (user_id,))
            row = cursor.fetchone()
            assert row is not None
            cursor.execute('INSERT INTO conference_admins(conference_id,user_id) VALUES (%s,%s)', (conference_id, row[0]))
    payload = data.model_dump()
    payload['authors'].append({**payload['authors'][0], 'email': 'other@example.com', 'author_order': 2, 'corresponding_order': None})
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token']}
    saved = client.post(f'/api/conferences/{conference_id}/papers', headers=headers, json=payload)
    assert saved.status_code == 201
    with TestClient(app) as other:
        assert other.get('/api/me/papers').status_code == 401
        assert other.get(saved.headers['location']).status_code == 401
        assert other.post('/api/auth/login', headers=ORIGIN, json={'email': 'other@example.com', 'password': OLD}).status_code == 200
        assert other.get('/api/me/papers').json()['total'] == 0
        assert other.get(saved.headers['location']).status_code == 404
        assert other.get('/api/papers/99999').status_code == 404


def test_registration_route_guards(environment: TestEnvironment) -> None:
    """写入接口检查来源、CSRF、额外字段和首次改密，拒绝时不产生论文。"""
    _, client, database, user_id = environment
    conference_id, data = ready(environment)
    path = f'/api/conferences/{conference_id}/papers'
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token']}
    assert client.post(path, headers=ORIGIN, json=data.model_dump()).status_code == 403
    assert client.post(path, headers={**headers, 'Origin': 'https://example.com'}, json=data.model_dump()).status_code == 403
    assert client.post(path, headers=headers, json={**data.model_dump(), 'submitter_id': '2'}).status_code == 422
    assert client.post(path, headers=headers, json={**data.model_dump(), 'body_file_id': '1'}).status_code == 404
    # 合法JSON即使字段内容过大，也先返回表单大小限制
    assert client.post(path, headers=headers, json={**data.model_dump(), 'abstract_en': 'a' * (2 * 1024 * 1024)}).status_code == 413
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE users SET must_change_password=TRUE WHERE id=%s', (user_id,))
    assert client.post(path, headers=headers, json=data.model_dump()).status_code == 403
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM papers')
            assert cursor.fetchone() == (0,)
