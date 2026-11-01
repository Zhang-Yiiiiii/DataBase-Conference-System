from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from psycopg2.extensions import connection as DatabaseConnection

from app.modules.files.service import FileService
from test_auth import TestEnvironment, environment, ORIGIN, OLD
from test_conference_timeline import prepare
from test_portal import prepare_publication


def png() -> bytes:
    """生成可实际解码的小图片供上传测试使用。"""
    output = BytesIO()
    Image.new('RGB', (16, 12), 'green').save(output, format='PNG')
    return output.getvalue()


def upload(client: TestClient, conference_id: int, headers: dict[str, str]) -> str:
    """通过multipart接口上传图片，返回字符串文件编号。"""
    response = client.post(f'/api/manage/conferences/{conference_id}/files/logo', headers=headers,
                           files={'file': ('单位.png', png(), 'image/png')})
    assert response.status_code == 201, response.text
    assert set(response.json()) == {'id', 'original_name', 'file_type', 'size_bytes'}
    return str(response.json()['id'])


def test_logo_publication_permissions(environment: TestEnvironment) -> None:
    """未关联仅本人可读，关联后随会议权限变化；下架后访客的区间请求也被拒绝。"""
    app, client, database, user_id = environment
    conference_id, headers, organization_id = prepare_publication(environment)
    base = f'/api/manage/conferences/{conference_id}'
    file_id = upload(client, conference_id, headers)
    url = f'/api/files/{file_id}/content'
    with TestClient(app) as visitor:
        assert visitor.get(url).status_code == 403
        own = client.get(url)
        assert own.status_code == 200 and own.content == png()
        assert own.headers['cache-control'] == 'no-store'
        assert client.head(url).status_code == 200
        partial = client.get(url, headers={'Range': 'bytes=0-7'})
        assert partial.status_code == 206 and partial.content == png()[:8]
        assert 'attachment' in client.get(url + '?disposition=attachment').headers['content-disposition']
        saved = client.put(base + f'/organizations/{organization_id}', headers=headers,
                           json={'name': '主办大学', 'organization_type': 'host', 'logo_file_id': file_id})
        assert saved.status_code == 200, saved.text
        headers['If-Match'] = saved.headers['etag']
        assert visitor.get(url).status_code == 403
        with database.transaction() as connection:
            with connection.cursor() as cursor:
                cursor.execute('SELECT cleanup_after FROM files WHERE id=%s', (file_id,))
                assert cursor.fetchone() == (None,)
        published = client.post(base + '/publication', headers=headers, json={'is_published': True})
        assert published.status_code == 200
        headers['If-Match'] = published.headers['etag']
        assert visitor.get(url).content == png()
        assert visitor.get(f'/api/conferences/{conference_id}').json()['organizations'][0]['logo_file_id'] == file_id
        assert client.post(base + '/publication', headers=headers, json={'is_published': False}).status_code == 200
        assert visitor.head(url).status_code == 403
        assert visitor.get(url, headers={'Range': 'bytes=0-7'}).status_code == 403
        # 原上传者失去会议身份后，也不能继续读取已关联的私有Logo
        with database.transaction() as connection:
            with connection.cursor() as cursor:
                cursor.execute('DELETE FROM conference_admins WHERE conference_id=%s AND user_id=%s', (conference_id, user_id))
        assert client.get(url).status_code == 403
        assert client.post(base + '/files/logo', headers=headers, files={'file': ('x.png', png())}).status_code == 403


def test_upload_validation_and_compensation(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    """无效图片和无权限上传不留记录，数据库写入失败会删除刚保存的磁盘文件。"""
    app, client, database, _ = environment
    conference_id, headers = prepare(environment)
    url = f'/api/manage/conferences/{conference_id}/files/logo'
    assert client.post(url, files={'file': ('a.png', png())}).status_code == 403
    assert client.post(url, headers={**headers, 'Origin': 'https://example.com'}, files={'file': ('a.png', png())}).status_code == 403
    for name, content in [('x.png', b''), ('x.png', b'not a picture'), ('x.jpg', png()),
                          ('x.svg', png()), ('x.png', b'x' * (2 * 1024 * 1024 + 1))]:
        assert client.post(url, headers=headers, files={'file': (name, content)}).status_code == 422
    service: FileService = app.state.file_service

    def fail_create(connection: DatabaseConnection, name: str, key: str, file_type: str, size: int, user_id: int) -> int:
        """模拟磁盘写入成功后的数据库异常。"""
        raise RuntimeError('模拟数据库失败')

    monkeypatch.setattr(service.repository, 'create', fail_create)
    with pytest.raises(RuntimeError, match='模拟数据库失败'):
        client.post(url, headers=headers, files={'file': ('x.png', png())})
    assert list(service.storage.root.glob('*')) == []
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM files')
            assert cursor.fetchone() == (0,)
    with pytest.raises(ValueError):
        service.storage.path('../outside.png')


def test_logo_replacement_and_cleanup(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    """替换Logo安排清理，过期未关联文件删除，已关联文件保留，删除失败可重试。"""
    app, client, database, _ = environment
    conference_id, headers, organization_id = prepare_publication(environment)
    base = f'/api/manage/conferences/{conference_id}'
    first = upload(client, conference_id, headers)
    second = upload(client, conference_id, headers)
    abandoned = upload(client, conference_id, headers)
    for file_id in (first, second):
        saved = client.put(base + f'/organizations/{organization_id}', headers=headers,
                           json={'name': '主办大学', 'organization_type': 'host', 'logo_file_id': file_id})
        assert saved.status_code == 200
        headers['If-Match'] = saved.headers['etag']
    service: FileService = app.state.file_service
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT cleanup_after IS NOT NULL FROM files WHERE id=%s', (first,))
            assert cursor.fetchone() == (True,)
            # 即使已关联文件误入清理候选，也必须保留
            cursor.execute("UPDATE files SET cleanup_after=clock_timestamp()-INTERVAL '1 hour'")
    assert service.cleanup_unused() == 2
    assert client.get(f'/api/files/{first}/content').status_code == 404
    assert client.get(f'/api/files/{abandoned}/content').status_code == 404
    assert client.get(f'/api/files/{second}/content').status_code == 200
    removed = client.put(base + f'/organizations/{organization_id}', headers=headers,
                         json={'name': '主办大学', 'organization_type': 'host', 'logo_file_id': None})
    assert removed.status_code == 200
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE files SET cleanup_after=clock_timestamp()-INTERVAL '1 hour'")

    def fail_remove(key: str) -> None:
        """模拟文件暂时被其他程序占用。"""
        raise PermissionError('文件被占用')

    monkeypatch.setattr(service.storage, 'remove', fail_remove)
    assert service.cleanup_unused() == 0
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT cleanup_attempts, last_cleanup_error FROM files WHERE id=%s', (second,))
            assert cursor.fetchone() == (1, '文件删除失败')


def test_logo_link_scope_and_rollback(environment: TestEnvironment) -> None:
    """拒绝其他业务占用的文件，保存冲突不产生关联，删除最后主办单位时回滚清理标记。"""
    app, client, database, user_id = environment
    conference_id, headers, organization_id = prepare_publication(environment)
    base = f'/api/manage/conferences/{conference_id}'
    file_id = upload(client, conference_id, headers)
    data = {'name': '主办大学', 'organization_type': 'host', 'logo_file_id': file_id}
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE users SET photo_file_id=%s WHERE id=%s', (file_id, user_id))
    assert client.put(base + f'/organizations/{organization_id}', headers=headers, json=data).status_code == 409
    assert client.get(f'/api/files/{file_id}/content').status_code == 200
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE users SET photo_file_id=NULL WHERE id=%s', (user_id,))
    saved = client.put(base + f'/organizations/{organization_id}', headers=headers, json=data)
    assert saved.status_code == 200
    assert client.put(base + f'/organizations/{organization_id}', headers=headers, json=data).status_code == 409
    headers['If-Match'] = saved.headers['etag']
    # 同一文件不能同时作为另一个单位的Logo
    assert client.post(base + '/organizations', headers=headers, json=data).status_code == 409
    published = client.post(base + '/publication', headers=headers, json={'is_published': True})
    assert published.status_code == 200
    headers['If-Match'] = published.headers['etag']
    assert client.request('DELETE', base + f'/organizations/{organization_id}', headers=headers, json={}).status_code == 422
    service: FileService = app.state.file_service
    with database.transaction() as connection:
        record = service.repository.find(connection, int(file_id))
        assert record is not None and record.cleanup_after is None


def test_coadmin_can_keep_existing_logo(environment: TestEnvironment) -> None:
    """共同管理员可读取和保留现有Logo，不能抢用另一人的未关联文件。"""
    app, client, database, user_id = environment
    conference_id, headers, organization_id = prepare_publication(environment)
    base = f'/api/manage/conferences/{conference_id}'
    first = upload(client, conference_id, headers)
    pending = upload(client, conference_id, headers)
    saved = client.put(base + f'/organizations/{organization_id}', headers=headers,
                       json={'name': '主办大学', 'organization_type': 'host', 'logo_file_id': first})
    assert saved.status_code == 200
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""INSERT INTO users(email,password_hash,must_change_password)
                SELECT 'coadmin@example.com',password_hash,FALSE FROM users WHERE id=%s RETURNING id""", (user_id,))
            row = cursor.fetchone()
            assert row is not None
            other_id = int(row[0])
            cursor.execute('INSERT INTO conference_admins(conference_id,user_id) VALUES (%s,%s)', (conference_id, other_id))
    with TestClient(app) as other:
        session = other.post('/api/auth/login', headers=ORIGIN, json={'email': 'coadmin@example.com', 'password': OLD})
        assert session.status_code == 200
        other_headers = {**ORIGIN, 'X-CSRF-Token': session.json()['csrf_token'], 'If-Match': saved.headers['etag']}
        assert other.get(f'/api/files/{first}/content').status_code == 200
        assert other.get(f'/api/files/{pending}/content').status_code == 403
        assert other.put(base + f'/organizations/{organization_id}', headers=other_headers,
                         json={'name': '新名称', 'organization_type': 'host', 'logo_file_id': pending}).status_code == 403
        kept = other.put(base + f'/organizations/{organization_id}', headers=other_headers,
                         json={'name': '新名称', 'organization_type': 'host', 'logo_file_id': first})
        assert kept.status_code == 200
        assert kept.json()['items'][0]['logo_file_id'] == first
        # 兼容省略Logo字段的文字修改请求
        other_headers['If-Match'] = kept.headers['etag']
        omitted = other.put(base + f'/organizations/{organization_id}', headers=other_headers,
                            json={'name': '又一次修改', 'organization_type': 'host'})
        assert omitted.status_code == 200 and omitted.json()['items'][0]['logo_file_id'] == first
