from fastapi.testclient import TestClient

from app.modules.files.service import FileService
from test_auth import TestEnvironment, environment, login, ORIGIN, OLD
from test_files import png


def prepare_photo(environment: TestEnvironment) -> dict[str, str]:
    """登录已完成改密的普通用户，不赋予会议或平台权限。"""
    _, client, database, user_id = environment
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE users SET must_change_password=FALSE WHERE id=%s', (user_id,))
    session = login(client)
    assert session.status_code == 200
    return {**ORIGIN, 'X-CSRF-Token': session.json()['csrf_token'], 'If-Match': client.get('/api/me').headers['etag']}


def upload_photo(client: TestClient, headers: dict[str, str]) -> str:
    """上传测试照片并返回文件编号。"""
    result = client.post('/api/me/files/photo', headers=headers, files={'file': ('photo.png', png(), 'image/png')})
    assert result.status_code == 201, result.text
    return str(result.json()['id'])


def test_photo_save_replace_remove(environment: TestEnvironment) -> None:
    """上传不改变资料，保存才关联；旧版本不能替换，省略保留、空值移除、旧图可清理。"""
    app, client, database, _ = environment
    headers = prepare_photo(environment)
    first = upload_photo(client, headers)
    assert client.get('/api/me').json()['photo_file_id'] is None
    data = {'name': '学习账号', 'phone': '123456', 'photo_file_id': first}
    saved = client.put('/api/me', headers=headers, json=data)
    assert saved.status_code == 200, saved.text
    assert saved.json()['photo_file_id'] == first
    assert client.get(f'/api/files/{first}/content').content == png()
    second = upload_photo(client, headers)
    assert client.put('/api/me', headers=headers, json={**data, 'photo_file_id': second}).status_code == 409
    assert client.get('/api/me').json()['photo_file_id'] == first
    service: FileService = app.state.file_service
    with database.transaction() as connection:
        record = service.repository.find(connection, int(second))
        assert record is not None and record.cleanup_after is not None
    headers['If-Match'] = saved.headers['etag']
    replaced = client.put('/api/me', headers=headers, json={**data, 'photo_file_id': second})
    assert replaced.status_code == 200
    headers['If-Match'] = replaced.headers['etag']
    kept = client.put('/api/me', headers=headers, json={'name': '新姓名', 'phone': '123456'})
    assert kept.status_code == 200 and kept.json()['photo_file_id'] == second
    headers['If-Match'] = kept.headers['etag']
    removed = client.put('/api/me', headers=headers, json={**data, 'photo_file_id': None})
    assert removed.status_code == 200 and removed.json()['photo_file_id'] is None
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM files WHERE cleanup_after IS NOT NULL')
            assert cursor.fetchone() == (2,)
            cursor.execute("UPDATE files SET cleanup_after=clock_timestamp()-INTERVAL '1 hour'")
    assert service.cleanup_unused() == 2
    assert client.get(f'/api/files/{second}/content').status_code == 404


def test_photo_private_and_cross_user_link(environment: TestEnvironment) -> None:
    """照片对访客和其他用户不可见，也不能关联其他人的上传；清理保留已关联照片。"""
    app, client, database, user_id = environment
    headers = prepare_photo(environment)
    photo_id = upload_photo(client, headers)
    url = f'/api/files/{photo_id}/content'
    with TestClient(app) as other:
        assert other.get(url).status_code == 403
        assert client.put('/api/me', headers=headers, json={'name': '学习账号', 'phone': '123', 'photo_file_id': photo_id}).status_code == 200
        assert other.get(url).status_code == 403
        with database.transaction() as connection:
            with connection.cursor() as cursor:
                cursor.execute("""INSERT INTO users(email,password_hash,must_change_password)
                    SELECT 'other@example.com',password_hash,FALSE FROM users WHERE id=%s""", (user_id,))
        session = other.post('/api/auth/login', headers=ORIGIN, json={'email': 'other@example.com', 'password': OLD})
        assert session.status_code == 200
        other_headers = {**ORIGIN, 'X-CSRF-Token': session.json()['csrf_token'], 'If-Match': other.get('/api/me').headers['etag']}
        assert other.head(url).status_code == 403
        assert other.get(url, headers={'Range': 'bytes=0-7'}).status_code == 403
        denied = other.put('/api/me', headers=other_headers, json={'name': '其他用户', 'phone': '456', 'photo_file_id': photo_id})
        assert denied.status_code == 403
        assert other.get('/api/me').json()['photo_file_id'] is None
    assert client.get(url, headers={'Range': 'bytes=0-7'}).status_code == 206
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE files SET cleanup_after=clock_timestamp()-INTERVAL '1 hour'")
    assert app.state.file_service.cleanup_unused() == 0
    assert client.get(url).content == png()


def test_photo_upload_guards_and_invalid_reference(environment: TestEnvironment) -> None:
    """上传检查会话、首次改密、来源及CSRF；无效图片和文件编号不会改变个人资料。"""
    _, client, _, _ = environment
    url = '/api/me/files/photo'
    assert client.post(url, headers=ORIGIN, files={'file': ('x.png', png())}).status_code in (401, 403)
    session = login(client)
    initial_headers = {**ORIGIN, 'X-CSRF-Token': session.json()['csrf_token']}
    assert client.post(url, headers=initial_headers, files={'file': ('x.png', png())}).status_code == 403
    headers = prepare_photo(environment)
    assert client.post(url, headers=ORIGIN, files={'file': ('x.png', png())}).status_code == 403
    assert client.post(url, headers={**headers, 'Origin': 'https://example.com'}, files={'file': ('x.png', png())}).status_code == 403
    for name, data in [('x.png', b'bad'), ('x.jpg', png()), ('x.png', b'x' * (2 * 1024 * 1024 + 1))]:
        assert client.post(url, headers=headers, files={'file': (name, data)}).status_code == 422
    for value in ['0', '-1', 'bad', '9223372036854775808', '']:
        assert client.put('/api/me', headers=headers, json={'name': '测试', 'phone': '123', 'photo_file_id': value}).status_code == 422
    assert client.put('/api/me', headers=headers, json={'name': '测试', 'phone': '123', 'photo_file_id': '99999'}).status_code == 404
    assert client.get('/api/me').headers['etag'] == headers['If-Match']
