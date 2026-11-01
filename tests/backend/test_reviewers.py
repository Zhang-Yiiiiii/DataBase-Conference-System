from concurrent.futures import ThreadPoolExecutor

import pytest
from cryptography.fernet import Fernet

from app.core.errors import BusinessError
from app.modules.reviewers.schemas import ReviewerCreate
from app.modules.conferences.schemas import ConferenceCreate
from test_auth import TestEnvironment, environment, ORIGIN
from test_conference_timeline import prepare


def form(email: str = 'expert@example.com') -> ReviewerCreate:
    """生成添加审稿人的基本表单。"""
    return ReviewerCreate(email=email, name='专家姓名', institution='测试大学', department='计算机学院')


def test_create_reuse_duplicate_and_pagination(environment: TestEnvironment) -> None:
    """新建账号与邮件、复用资料、重复添加及本会议分页均使用真实数据库验证。"""
    app, client, database, user_id = environment
    conference_id, headers = prepare(environment)
    url = f'/api/manage/conferences/{conference_id}/reviewers'
    created = client.post(url, headers=headers, json=form(' Expert@Example.com ').model_dump())
    assert created.status_code == 201, created.text
    result = created.json()
    assert result['account_created'] and result['membership_created']
    assert result['reviewer']['email'] == 'expert@example.com'
    assert result['reviewer']['review_capacity'] == 0
    assert 'password' not in created.text
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT password_hash,must_change_password,email_verified_at FROM users WHERE id=%s', (result['reviewer']['user_id'],))
            before = cursor.fetchone()
            assert before is not None and before[1] and before[2] is None
            cursor.execute('SELECT COUNT(*) FROM email_tasks')
            assert cursor.fetchone() == (1,)
            cursor.execute('SELECT payload_ciphertext FROM email_tasks')
            encrypted = cursor.fetchone()
            assert encrypted is not None
            key_file = app.state.auth_service.notifications.key_file
            assert key_file is not None
            body = Fernet(key_file.read_bytes().strip()).decrypt(bytes(encrypted[0])).decode()
            password = body.split('初始密码：', 1)[1].split('\n', 1)[0]
            assert len(password) == 16 and app.state.auth_service.passwords.verify(before[0], password)
    duplicate = client.post(url, headers=headers, json={**form().model_dump(), 'name': '不能覆盖'})
    assert duplicate.status_code == 200 and not duplicate.json()['membership_created']
    assert duplicate.json()['reviewer']['name'] == '专家姓名'
    other = app.state.conference_service.create_conference(ConferenceCreate(name='另一会议', admin_user_ids=[user_id]))
    reused = app.state.reviewer_service.add(other, user_id, form())
    assert not reused.account_created and reused.membership_created
    assert reused.reviewer.user_id == result['reviewer']['user_id']
    assert client.get(url + '?page_size=1&page=2').json()['items'] == []
    assert client.get(url).json()['total'] == 1
    assert client.get(url + '?page=0').status_code == 422
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT password_hash,must_change_password,email_verified_at FROM users WHERE id=%s', (result['reviewer']['user_id'],))
            assert cursor.fetchone() == before
            cursor.execute('SELECT COUNT(*) FROM email_tasks')
            assert cursor.fetchone() == (1,)


def test_existing_author_can_be_reviewer(environment: TestEnvironment) -> None:
    """当前账号可以同时拥有会议管理、投稿和审稿身份，不覆盖已有个人资料。"""
    app, _, database, user_id = environment
    conference_id, _ = prepare(environment)
    result = app.state.reviewer_service.add(conference_id, user_id, form('learner@example.com'))
    assert not result.account_created and result.reviewer.name == '学习账号'
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM email_tasks')
            assert cursor.fetchone() == (0,)


def test_permissions_and_mail_failure_rollback(environment: TestEnvironment) -> None:
    """只有本会议管理员能添加；邮件入队失败回滚新账号和会议身份。"""
    app, client, database, user_id = environment
    conference_id, headers = prepare(environment)
    url = f'/api/manage/conferences/{conference_id}/reviewers'
    assert client.post(url, headers=ORIGIN, json=form().model_dump()).status_code == 403
    assert client.post(url, headers=headers, json={**form().model_dump(), 'is_platform_admin': True}).status_code == 422
    with pytest.raises(BusinessError) as denied:
        app.state.reviewer_service.add(conference_id, user_id + 100, form())
    assert denied.value.status_code == 403
    with pytest.raises(BusinessError):
        app.state.reviewer_service.list_page(conference_id, user_id + 100, 1, 10)
    app.state.auth_service.notifications.key_file = None
    assert client.post(url, headers=headers, json=form().model_dump()).status_code == 503
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM users WHERE email='expert@example.com'")
            assert cursor.fetchone() == (0,)
            cursor.execute('SELECT COUNT(*) FROM conference_reviewers')
            assert cursor.fetchone() == (0,)


def test_concurrent_cross_conference_creation(environment: TestEnvironment) -> None:
    """两个会议同时录入同一邮箱，只建一个账号和一封初始密码邮件。"""
    app, _, database, user_id = environment
    first, _ = prepare(environment)
    second = app.state.conference_service.create_conference(ConferenceCreate(name='第二会议', admin_user_ids=[user_id]))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda conference_id: app.state.reviewer_service.add(conference_id, user_id, form()), [first, second]))
    assert sum(result.account_created for result in results) == 1
    assert results[0].reviewer.user_id == results[1].reviewer.user_id
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM conference_reviewers')
            assert cursor.fetchone() == (2,)
            cursor.execute('SELECT COUNT(*) FROM email_tasks')
            assert cursor.fetchone() == (1,)
