from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Event
from fastapi.testclient import TestClient
from psycopg2.extensions import connection as DatabaseConnection
import pytest

from app.modules.notifications.mail_service import NotificationService
from app.core.errors import BusinessError
from app.modules.papers.scheduler import poll_deadlines
from test_auth import environment, TestEnvironment, ORIGIN, OLD
from test_assignment_adjustments import setup
from test_mail import FakeSender, make_worker


def open_time(environment: TestEnvironment, cid: int) -> None:
    """将隔离测试会议推进到审稿阶段。"""
    _, _, database, _ = environment
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE conferences SET abstract_due_at=clock_timestamp()-INTERVAL '3 hours', paper_due_at=clock_timestamp()-INTERVAL '2 hours', review_starts_at=clock_timestamp()-INTERVAL '1 hour' WHERE id=%s", (cid,))


def published(environment: TestEnvironment) -> tuple[int, int, list[int], list[int]]:
    """准备两份已发布任务和可登录的审稿账号，尚未到审稿开始时间。"""
    app, _, database, operator = environment
    cid, pid, reviewers, headers = setup(environment)
    generated = app.state.assignment_service.generate(cid, operator, headers['If-Match'])
    result = app.state.assignment_service.publish(cid, operator, generated.etag)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE users SET must_change_password=FALSE,password_hash=(SELECT password_hash FROM users WHERE id=%s) WHERE id IN (%s,%s)', (operator,*reviewers))
            cursor.execute("UPDATE email_tasks SET status='cancelled',payload_ciphertext=NULL WHERE event_key LIKE 'initial-password:%%'")
            cursor.execute("UPDATE review_tasks SET published_at=clock_timestamp()-INTERVAL '2 seconds' WHERE conference_id=%s", (cid,))
    return cid, pid, reviewers, [task.id for task in result.tasks]


def test_workspace_time_identity_files_and_read(environment: TestEnvironment) -> None:
    """任务按时间开放，作者及另一审稿人不能冒用任务，文件也检查归属。"""
    app, author, _, _ = environment
    cid, _, reviewers, task_ids = published(environment)
    assert app.state.task_open_service.check_due() == 0
    with TestClient(app) as client:
        login = client.post('/api/auth/login', headers=ORIGIN, json={'email':'a@example.com','password':OLD})
        assert login.status_code == 200
        headers = {**ORIGIN,'X-CSRF-Token':login.json()['csrf_token']}
        assert client.get('/api/me/review-tasks').json()['total'] == 0
        assert client.get(f'/api/review-tasks/{task_ids[0]}/paper').status_code == 404
        open_time(environment, cid)
        assert app.state.task_open_service.check_due() == 2
        listing = client.get('/api/me/review-tasks?page_size=1')
        assert listing.status_code == 200 and listing.json()['total'] == 1
        tid = listing.json()['items'][0]['id']
        detail = client.get(f'/api/review-tasks/{tid}/paper')
        assert detail.status_code == 200, detail.text
        data = detail.json()
        assert 'authors' not in data and 'email' not in detail.text and 'original_name' not in detail.text
        body = data['body']
        url = f"/api/review-tasks/{tid}/files/{body['id']}/content"
        assert client.get(url).status_code == 200
        assert client.head(url).status_code == 200
        assert client.get(url, headers={'Range':'bytes=0-9'}).status_code == 206
        assert body['name'] in client.get(url).headers['content-disposition']
        generic = client.get(f"/api/files/{body['id']}/content")
        assert f"review-file-{body['id']}.pdf" in generic.headers['content-disposition']
        assert client.get(f'/api/review-tasks/{tid}/files/9223372036854775807/content').status_code == 404
        assert author.get(f'/api/review-tasks/{tid}/paper').status_code == 404
        other = next(task_id for task_id in task_ids if str(task_id) != tid)
        assert client.get(f'/api/review-tasks/{other}/paper').status_code == 404
        messages = client.get('/api/me/notifications').json()
        assert messages['unread_count'] == messages['total'] == 1
        mid = messages['items'][0]['id']
        read_url = f'/api/me/notifications/{mid}/read'
        assert client.post(read_url, json={}).status_code == 403
        first = client.post(read_url, json={}, headers=headers)
        assert first.status_code == 200 and first.json()['read_at']
        assert client.post(read_url, json={}, headers=headers).json()['read_at'] == first.json()['read_at']
        assert client.get('/api/me/notifications').json()['unread_count'] == 0
        with pytest.raises(BusinessError) as denied:
            app.state.inbox_service.mark_read(reviewers[1], int(mid))
        assert denied.value.status_code == 404
        assert client.get('/api/me/review-tasks?page=0').status_code == 422


def test_open_events_concurrent_and_worker(environment: TestEnvironment) -> None:
    """并发扫描只生成一份消息和邮件，投递完成后不再重复领取。"""
    app, _, database, _ = environment
    cid, _, _, _ = published(environment)
    open_time(environment, cid)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: app.state.task_open_service.check_due(), range(2)))
    assert sum(results) == 2
    assert app.state.task_open_service.check_due() == 0
    make_mail_due(environment)
    sender = FakeSender()
    worker = make_worker(environment, sender)
    outcomes = [worker.run_once(), worker.run_once(), worker.run_once()]
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT event_key,status,next_attempt_at,payload_expires_at,clock_timestamp() FROM email_tasks WHERE notification_id IS NOT NULL")
            assert outcomes == [True, True, False], cursor.fetchall()
    assert {message[0] for message in sender.messages} == {'a@example.com','b@example.com'}
    assert all('评审任务已开放' in message[2] for message in sender.messages)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM email_tasks WHERE notification_id IS NOT NULL AND status='sent' AND payload_ciphertext IS NULL")
            assert cursor.fetchone() == (2,)


def test_event_transaction_rollback_and_late_publication(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    """审稿已开始后补发任务也能通知；邮件入队失败时站内消息一并回滚。"""
    app, _, _, operator = environment
    cid, _, _, headers = setup(environment)
    open_time(environment, cid)
    service = app.state.assignment_service
    generated = service.generate(cid, operator, service.get_plan(cid, operator).etag)
    assert app.state.task_open_service.check_due() == 0
    service.publish(cid, operator, generated.etag)
    with environment[2].transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE review_tasks SET published_at=clock_timestamp()-INTERVAL '2 seconds' WHERE conference_id=%s", (cid,))
    original = NotificationService.enqueue_task_open

    def fail(self: NotificationService, connection: DatabaseConnection, task_id: int, notification_id: int,
             email: str, content: str, expires_at: datetime) -> None:
        raise RuntimeError('模拟邮件入队失败')

    monkeypatch.setattr(NotificationService, 'enqueue_task_open', fail)
    with pytest.raises(RuntimeError):
        app.state.task_open_service.check_due()
    monkeypatch.setattr(NotificationService, 'enqueue_task_open', original)
    assert app.state.task_open_service.check_due() == 2


def test_withdrawal_stops_files_and_cancels_mail(environment: TestEnvironment) -> None:
    """通知产生后撤稿，列表保留停止状态，待发送提醒取消，消息历史保留。"""
    app, _, _, operator = environment
    cid, pid, reviewers, _ = published(environment)
    open_time(environment, cid)
    app.state.task_open_service.check_due()
    make_mail_due(environment)
    paper = app.state.paper_service.get_owned(pid, operator)
    app.state.paper_lifecycle_service.close(pid, operator, f'"{paper.updated_at.isoformat()}"', '撤稿测试')
    tasks = app.state.review_task_service.list_tasks(reviewers[0], 1, 10)
    assert tasks.total == 1 and tasks.items[0].stopped
    with pytest.raises(BusinessError):
        app.state.review_task_service.paper(reviewers[0], int(tasks.items[0].id))
    sender = FakeSender()
    worker = make_worker(environment, sender)
    assert worker.run_once() and worker.run_once() and not sender.messages
    assert app.state.inbox_service.list_messages(reviewers[0],1,10).total == 1


def test_scheduler_discovers_open_tasks(environment: TestEnvironment) -> None:
    """不访问页面，后台轮询也会发现任务并生成通知。"""
    app, _, _, _ = environment
    cid, _, reviewers, _ = published(environment)
    open_time(environment, cid)
    stop = Event()
    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(poll_deadlines, app.state.paper_lifecycle_service, stop, 0.02, app.state.task_open_service)
        try:
            for _ in range(100):
                if app.state.inbox_service.list_messages(reviewers[0],1,10).total:
                    break
                stop.wait(0.02)
            assert app.state.inbox_service.list_messages(reviewers[0],1,10).total == 1
        finally:
            stop.set()
            future.result(timeout=10)


def test_task_mail_retry_and_expiry(environment: TestEnvironment) -> None:
    """任务提醒沿用重试机制，邮件过期后保留站内消息。"""
    app, _, database, _ = environment
    cid, _, reviewers, _ = published(environment)
    open_time(environment, cid)
    app.state.task_open_service.check_due()
    make_mail_due(environment)
    worker = make_worker(environment, FakeSender(TimeoutError()))
    assert worker.run_once()
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT attempt_count,next_attempt_at IS NOT NULL FROM email_tasks WHERE status='uncertain'")
            assert cursor.fetchone() == (1, True)
            cursor.execute("UPDATE email_tasks SET payload_expires_at=clock_timestamp()-INTERVAL '1 second' WHERE notification_id IS NOT NULL")
    sender = FakeSender()
    assert not make_worker(environment, sender).run_once()
    assert not sender.messages
    assert app.state.inbox_service.list_messages(reviewers[0],1,10).unread_count == 1


def make_mail_due(environment: TestEnvironment) -> None:
    """把测试邮件置于明确已到期状态，避免亚秒级时钟回跳影响立即领取。"""
    with environment[2].transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE email_tasks SET next_attempt_at=clock_timestamp()-INTERVAL '2 seconds' WHERE notification_id IS NOT NULL")
