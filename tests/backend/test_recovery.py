import re
from concurrent.futures import ThreadPoolExecutor
import pytest
from app.core.errors import BusinessError
from app.modules.auth.recovery import ResetConfirm
from test_auth import environment, TestEnvironment, ORIGIN
from test_mail import FakeSender, make_worker
from test_portal import prepare_publication


def reset_token(environment: TestEnvironment) -> str:
    app, _, _, _ = environment
    app.state.recovery_service.request('learner@example.com')
    sender = FakeSender()
    worker = make_worker(environment,sender)
    assert worker.run_once()
    match = re.search(r'reset_token=([A-Za-z0-9_-]+)',sender.messages[-1][2])
    assert match is not None
    return match[1]


def test_reset_once_and_old_session(environment: TestEnvironment) -> None:
    app, client, _, _ = environment
    prepare_publication(environment)
    token = reset_token(environment)
    data = {'token':token,'new_password':'New-password-123'}
    assert client.post('/api/auth/password-reset/confirm',headers=ORIGIN,json=data).status_code == 204
    assert client.get('/api/auth/session').status_code == 401
    assert client.post('/api/auth/password-reset/confirm',headers=ORIGIN,json=data).status_code == 422
    assert client.post('/api/auth/login',headers=ORIGIN,json={'email':'learner@example.com','password':'Initial-password-123'}).status_code == 401
    assert client.post('/api/auth/login',headers=ORIGIN,json={'email':'learner@example.com','password':'New-password-123'}).status_code == 200


def test_reset_concurrent_and_expiry(environment: TestEnvironment) -> None:
    app, _, database, _ = environment
    token = reset_token(environment)
    def confirm(_: int) -> str:
        try:
            app.state.recovery_service.confirm(ResetConfirm(token=token,new_password='Concurrent-123'))
            return 'saved'
        except BusinessError as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(confirm,[1,2])) == ['RESET_INVALID','saved']
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE password_reset_tokens SET created_at=clock_timestamp()-INTERVAL '2 hours',expires_at=clock_timestamp()-INTERVAL '1 hour',revoked_at=NULL,used_at=NULL")
    with pytest.raises(BusinessError): app.state.recovery_service.confirm(ResetConfirm(token=token,new_password='Expired-123'))


def test_change_password_and_uniform_request(environment: TestEnvironment) -> None:
    app, client, database, _ = environment
    prepare_publication(environment)
    for email in ['missing@example.com','learner@example.com','learner@example.com']:
        assert client.post('/api/auth/password-reset/request',headers=ORIGIN,json={'email':email}).status_code == 202
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT count(*) FROM password_reset_tokens')
            row = cursor.fetchone()
            assert row is not None and row[0] == 1
    headers = {**ORIGIN,'X-CSRF-Token':client.get('/api/auth/session').json()['csrf_token']}
    data = {'current_password':'Initial-password-123','new_password':'Changed-123'}
    assert client.post('/api/auth/password/change',headers=ORIGIN,json=data).status_code == 403
    assert client.post('/api/auth/password/change',headers=headers,json={**data,'current_password':'wrong-password'}).status_code == 422
    assert client.post('/api/auth/password/change',headers=headers,json=data).status_code == 204
    assert client.get('/api/auth/session').status_code == 401
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT count(*) FROM password_reset_tokens WHERE revoked_at IS NULL')
            row = cursor.fetchone()
            assert row is not None and row[0] == 0
