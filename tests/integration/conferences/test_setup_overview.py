from app.modules.auth.bootstrap import PlatformBootstrap
from tests.helpers.auth import ORIGIN, TestEnvironment
from tests.helpers.schedule import ready


def test_platform_bootstrap_preserves_password(environment: TestEnvironment) -> None:
    app, _, database, operator = environment
    bootstrap = PlatformBootstrap(app.state.auth_service)
    with database.transaction() as connection:
        old = app.state.auth_service.repository.find_by_email(connection,'learner@example.com')
    bootstrap.promote('learner@example.com')
    with database.transaction() as connection:
        current = app.state.auth_service.repository.lock_user(connection,operator)
        assert old is not None and current is not None
        assert current['is_platform_admin'] and current['password_hash'] == old['password_hash']
    bootstrap.promote('platform-new@example.com')
    with database.transaction() as connection:
        created = app.state.auth_service.repository.find_by_email(connection,'platform-new@example.com')
        assert created is not None
        user = app.state.auth_service.repository.lock_user(connection,created['id'])
        assert user is not None and user['is_platform_admin'] and user['must_change_password']


def test_overview_and_chinese_lengths(environment: TestEnvironment) -> None:
    _, client, _, _ = environment
    cid, _, _, _ = ready(environment)
    base = f'/api/manage/conferences/{cid}'
    headers = {**ORIGIN,'X-CSRF-Token':client.get('/api/auth/session').json()['csrf_token']}
    result = client.get(base+'/overview')
    assert result.status_code == 200, result.text
    assert result.json()['paper_count'] == 0
    topic = client.post(base+'/topics',headers=headers,json={'name':'专'*200})
    assert topic.status_code == 201, topic.text
    assert client.post(base+'/topics',headers=headers,json={'name':'专'*201}).status_code == 422
    notice = client.post(base+'/announcements',headers=headers,json={'title':'通'*200})
    assert notice.status_code == 201, notice.text
    member = client.post(base+'/members',headers=headers,json={'name':'名'*100,'positions':['职'*100]})
    assert member.status_code == 201, member.text
    client.cookies.clear()
    assert client.get(base+'/overview').status_code == 401


def test_overview_does_not_close_submissions_early(environment: TestEnvironment) -> None:
    from tests.helpers.paper_lifecycle import expire, registered
    _, client, database, _ = environment
    cid, pid, _ = registered(environment,body=False)
    assert client.get(f'/api/manage/conferences/{cid}/overview').status_code == 200
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT eligibility FROM papers WHERE id=%s',(pid,))
            assert cursor.fetchone() == ('pending',)
    expire(environment,cid)
    assert client.get(f'/api/manage/conferences/{cid}/overview').status_code == 200
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT eligibility FROM papers WHERE id=%s',(pid,))
            assert cursor.fetchone() == ('ineligible',)
