from fastapi.testclient import TestClient
from test_auth import environment, TestEnvironment, ORIGIN, OLD
from test_conference_timeline import prepare
from test_files import png


def test_expert_profile_photo_and_version(environment: TestEnvironment) -> None:
    """管理员可维护本会议专家，保留账号凭据；照片在本人和管理员之间共享。"""
    app, client, database, uid = environment
    cid, headers = prepare(environment)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO users(email,password_hash,must_change_password) SELECT 'expert@example.com',password_hash,FALSE FROM users WHERE id=%s RETURNING id", (uid,))
            row = cursor.fetchone()
            assert row is not None
            expert_id = row[0]
            cursor.execute('INSERT INTO conference_reviewers(conference_id,user_id) VALUES (%s,%s)', (cid, expert_id))
    base = f'/api/manage/conferences/{cid}/experts/{expert_id}'
    initial = client.get(base)
    assert initial.status_code == 200, initial.text
    uploaded = client.post(base + '/photo', headers=headers, files={'file': ('expert.png', png())})
    assert uploaded.status_code == 201, uploaded.text
    photo = uploaded.json()['id']
    form = {'name': '评审专家', 'institution': '测试大学', 'department': '计算机学院', 'photo_file_id': photo, 'homepage': 'https://example.com'}
    saved = client.put(base, headers={**headers, 'If-Match': initial.headers['etag']}, json=form)
    assert saved.status_code == 200, saved.text
    assert saved.json()['email'] == 'expert@example.com' and saved.json()['photo_file_id'] == photo
    assert client.get('/api/files/' + photo + '/content').content == png()
    assert client.put(base, headers={**headers, 'If-Match': initial.headers['etag']}, json=form).status_code == 409
    assert client.put(base, headers={**headers, 'If-Match': saved.headers['etag']}, json={**form, 'email': 'changed@example.com'}).status_code == 422
    assert client.put(base, headers={**headers, 'If-Match': saved.headers['etag']}, json={**form, 'homepage': 'javascript:alert(1)'}).status_code == 422
    with TestClient(app) as expert:
        assert expert.get('/api/files/' + photo + '/content').status_code == 403
        assert expert.post('/api/auth/login', headers=ORIGIN, json={'email': 'expert@example.com', 'password': OLD}).status_code == 200
        assert expert.get('/api/me').json()['name'] == '评审专家'
        assert expert.get('/api/files/' + photo + '/content').content == png()
        assert expert.get(base).status_code == 404
    assert client.get(f'/api/manage/conferences/{cid}/experts/{uid}').status_code == 404
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM conference_admins WHERE conference_id=%s', (cid,))
    assert client.get(base).status_code == 404
    assert client.get('/api/files/' + photo + '/content').status_code == 403


def test_new_guest_photo_atomicity(environment: TestEnvironment) -> None:
    """新增嘉宾可同时保存照片；不可用照片会回滚开户和邮件任务。"""
    _, client, database, _ = environment
    cid, headers = prepare(environment)
    form = {'email': 'guest@example.com', 'name': '新嘉宾', 'institution': '大学', 'department': '学院', 'photo_file_id': '999999'}
    base = f'/api/manage/conferences/{cid}/guests'
    assert client.post(base, headers=headers, json=form).status_code == 404
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM users WHERE email='guest@example.com'")
            assert cursor.fetchone() == (0,)
            cursor.execute('SELECT count(*) FROM email_tasks')
            assert cursor.fetchone() == (0,)
    photo = client.post('/api/me/files/photo', headers=headers, files={'file': ('guest.png', png())}).json()['id']
    form['photo_file_id'] = photo
    saved = client.post(base, headers=headers, json=form)
    assert saved.status_code == 201, saved.text
    assert saved.json()['guest']['photo_file_id'] == photo
    assert client.get('/api/files/' + photo + '/content').status_code == 200
    assert client.post(base, headers=headers, json=form).status_code == 409
