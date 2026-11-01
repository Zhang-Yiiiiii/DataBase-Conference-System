from concurrent.futures import ThreadPoolExecutor
import pytest
from app.core.errors import BusinessError
from test_auth import environment, TestEnvironment, ORIGIN
from test_review_workspace import published, open_time
from test_mail import FakeSender, make_worker


def test_managed_mail_retry_and_scope(environment: TestEnvironment) -> None:
    app, client, database, operator = environment
    cid, _, _, _ = published(environment)
    open_time(environment,cid)
    app.state.task_open_service.check_due()
    service = app.state.mail_management_service
    worker = make_worker(environment,FakeSender(TimeoutError()))
    assert worker.run_once()
    page = service.list_tasks(cid,operator,1,10,'uncertain')
    assert page.total == 1
    task = page.items[0]
    assert 'payload_ciphertext' not in task.model_dump()
    assert task.last_error and '重复' in task.last_error
    headers = {**ORIGIN,'X-CSRF-Token':client.get('/api/auth/session').json()['csrf_token']}
    url = f'/api/manage/conferences/{cid}/mail-tasks/{task.id}/retry'
    assert client.post(url,headers=ORIGIN,json={}).status_code == 403
    assert client.post(url,headers=headers,json={}).status_code == 204
    assert client.post(url,headers=headers,json={}).status_code == 409
    sender = FakeSender()
    worker = make_worker(environment,sender)
    while worker.run_once():
        pass
    assert service.list_tasks(cid,operator,1,10,'sent').total == 2
    assert client.post(url,headers=headers,json={}).status_code == 409
    assert client.get(f'/api/manage/conferences/{cid+100}/mail-tasks').status_code == 404


def test_mail_concurrent_retry_and_invalid_business(environment: TestEnvironment) -> None:
    app, _, database, operator = environment
    cid, pid, _, _ = published(environment)
    open_time(environment,cid)
    app.state.task_open_service.check_due()
    worker = make_worker(environment,FakeSender(TimeoutError()))
    worker.run_once()
    service = app.state.mail_management_service
    task = service.list_tasks(cid,operator,1,10,'uncertain').items[0]
    def retry(_: int) -> str:
        try:
            service.retry(cid,operator,int(task.id))
            return 'queued'
        except BusinessError as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(retry,[1,2])) == ['MAIL_NOT_RETRYABLE','queued']
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE email_tasks SET status='failed',next_attempt_at=NULL WHERE id=%s",(task.id,))
            cursor.execute("UPDATE papers SET withdrawn_at=clock_timestamp(),withdrawal_reason='撤稿' WHERE id=%s",(pid,))
    with pytest.raises(BusinessError) as invalid:
        service.retry(cid,operator,int(task.id))
    assert invalid.value.code == 'MAIL_EXPIRED'
