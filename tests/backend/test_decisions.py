from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from threading import Event
import pytest
from fastapi.testclient import TestClient
from psycopg2.extensions import connection as DatabaseConnection
from app.core.errors import BusinessError
from app.modules.reviews.reassessment import ReassessmentForm
from app.modules.decisions.schemas import DecisionForm
from app.modules.papers.scheduler import poll_deadlines
from test_auth import environment,TestEnvironment,ORIGIN,OLD
from test_discussions import prepare,rebuttal_time
from test_review_workspace import make_mail_due
from test_mail import FakeSender,make_worker


def ready(environment: TestEnvironment) -> tuple[int,int,list[int],list[int]]:
    """第一位审稿人初审已发布，回复结束，复评尚未截止；第二位仍缺初审。"""
    app,_,database,_=environment
    cid,pid,users,tasks=prepare(environment)
    rebuttal_time(environment,cid)
    app.state.review_publication_service.check_due()
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET special_rebuttal_due_at=clock_timestamp()-INTERVAL '1 hour',special_reassessment_due_at=clock_timestamp()+INTERVAL '1 day',special_decision_publish_at=clock_timestamp()+INTERVAL '2 days' WHERE id=%s",(pid,))
            cursor.execute("UPDATE email_tasks SET status='cancelled',payload_ciphertext=NULL WHERE status<>'sent'")
    return cid,pid,users,tasks


def finish_review(environment: TestEnvironment,pid: int,uid: int,tid: int) -> None:
    """完成一份复评，并推进到复评截止之后。"""
    app,_,database,_=environment
    _,etag=app.state.reassessment_service.process(tid,uid)
    app.state.reassessment_service.process(tid,uid,ReassessmentForm(recommendation='accept',reason='维持建议，补充解释合理。'),etag)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET special_reassessment_due_at=clock_timestamp()-INTERVAL '2 seconds' WHERE id=%s",(pid,))


def test_reassessment_routes_and_version(environment: TestEnvironment) -> None:
    app,author,database,operator=environment
    cid,pid,users,tasks=ready(environment)
    url=f'/api/review-tasks/{tasks[0]}/reassessment'
    assert author.get(url).status_code==404
    original=app.state.initial_review_service.read(tasks[0],users[0])[0]
    with TestClient(app) as reviewer:
        login=reviewer.post('/api/auth/login',headers=ORIGIN,json={'email':'a@example.com','password':OLD})
        headers={**ORIGIN,'X-CSRF-Token':login.json()['csrf_token']}
        read=reviewer.get(url)
        assert read.status_code==200 and read.json()['can_edit']
        headers['If-Match']=read.headers['etag']
        assert reviewer.put(url,headers=ORIGIN,json={'recommendation':'accept','reason':'理由'}).status_code==403
        assert reviewer.put(url,headers=headers,json={'recommendation':'accept','reason':'  '}).status_code==422
        assert reviewer.put(url,headers=headers,json={'recommendation':'accept','reason':'x'*20001}).status_code==422
        saved=reviewer.put(url,headers=headers,json={'recommendation':'accept','reason':'  维持建议  '})
        assert saved.status_code==200 and saved.json()['form']['reason']=='维持建议'
        assert reviewer.put(url,headers=headers,json={'recommendation':'reject','reason':'旧版本'}).status_code==409
        headers['If-Match']=saved.headers['etag']
        modified=reviewer.put(url,headers=headers,json={'recommendation':'weak_accept','reason':'调整建议'})
        assert modified.json()['submitted_at']==saved.json()['submitted_at']
        assert reviewer.get('/api/me/review-tasks').json()['items'][0]['reassessment_submitted']
    assert app.state.initial_review_service.read(tasks[0],users[0])[0]==original
    assert not app.state.reassessment_service.process(tasks[1],users[1])[0].can_edit


def test_reassessment_exact_window_and_withdrawal(environment: TestEnvironment,monkeypatch: pytest.MonkeyPatch) -> None:
    app,_,database,operator=environment
    _,pid,users,tasks=ready(environment)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET special_rebuttal_due_at=clock_timestamp()+INTERVAL '1 hour' WHERE id=%s",(pid,))
    service=app.state.reassessment_service
    state,etag=service.process(tasks[0],users[0])
    current=state.starts_at-timedelta(microseconds=1)
    original=service.database.now

    def clock(connection: DatabaseConnection) -> datetime:
        return current

    monkeypatch.setattr(service.database,'now',clock)
    form=ReassessmentForm(recommendation='accept',reason='复评意见')
    with pytest.raises(BusinessError): service.process(tasks[0],users[0],form,etag)
    current=state.starts_at
    _,etag=service.process(tasks[0],users[0],form,etag)
    current=state.due_at-timedelta(microseconds=1)
    _,etag=service.process(tasks[0],users[0],form,etag)
    current=state.due_at
    with pytest.raises(BusinessError): service.process(tasks[0],users[0],form,etag)
    monkeypatch.setattr(service.database,'now',original)
    paper=app.state.paper_service.get_owned(pid,operator)
    app.state.paper_lifecycle_service.close(pid,operator,f'"{paper.updated_at.isoformat()}"','停止评审')
    assert not service.process(tasks[0],users[0])[0].can_edit


def test_decision_confirm_missing_revision_and_publish(environment: TestEnvironment) -> None:
    app,client,database,operator=environment
    cid,pid,users,tasks=ready(environment)
    service=app.state.decision_service
    state,etag=service.managed(cid,pid,operator)
    assert not state.can_confirm
    with pytest.raises(BusinessError): service.managed(cid,pid,operator,DecisionForm(decision='accept',reason='理由',acknowledge_missing=True),etag)
    finish_review(environment,pid,users[0],tasks[0])
    state,etag=service.managed(cid,pid,operator)
    assert (state.expected_count,state.completed_count,state.missing_count)==(2,1,1)
    with pytest.raises(BusinessError) as missing:
        service.managed(cid,pid,operator,DecisionForm(decision='accept',reason='理由'),etag)
    assert missing.value.code=='MISSING_REVIEWS_ACK_REQUIRED'
    first,version=service.managed(cid,pid,operator,DecisionForm(decision='reject',reason='待改进',acknowledge_missing=True),etag)
    assert first.decision and first.decision.published_at is None
    assert client.get(f'/api/papers/{pid}/decision').status_code==404
    revised,version=service.managed(cid,pid,operator,DecisionForm(decision='accept',reason='综合已有意见录用',acknowledge_missing=True),version)
    same,same_version=service.managed(cid,pid,operator,DecisionForm(decision='accept',reason='综合已有意见录用',acknowledge_missing=True),version)
    assert (same,same_version)==(revised,version)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET special_decision_publish_at=clock_timestamp()-INTERVAL '1 second' WHERE id=%s",(pid,))
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sum(executor.map(lambda _:service.check_due(),range(2)))==1
    visible=client.get(f'/api/papers/{pid}/decision')
    assert visible.status_code==200 and visible.json()['decision']['decision']=='accept'
    assert 'reviews' not in visible.json()
    locked,version=service.managed(cid,pid,operator)
    assert not locked.can_confirm and locked.can_exit
    with pytest.raises(BusinessError): service.managed(cid,pid,operator,DecisionForm(decision='reject',reason='不能改'),version)
    make_mail_due(environment)
    sender=FakeSender()
    assert make_worker(environment,sender).run_once() and len(sender.messages)==1
    assert sender.messages[0][0]=='learner@example.com'
    assert service.check_due()==0


def test_publication_rollback_and_missing_reminder(environment: TestEnvironment,monkeypatch: pytest.MonkeyPatch) -> None:
    app,_,database,operator=environment
    cid,pid,users,tasks=ready(environment)
    finish_review(environment,pid,users[0],tasks[0])
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET special_decision_publish_at=clock_timestamp()-INTERVAL '1 second' WHERE id=%s",(pid,))
    service=app.state.decision_service
    assert service.check_due()==0 and service.check_due()==0
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM notifications WHERE event_key LIKE 'decision-missing:%%'")
            assert cursor.fetchone()==(1,)
    _,etag=service.managed(cid,pid,operator)
    original=service.notifications.enqueue_notice

    def fail(connection: DatabaseConnection,event_key: str,notification_id: int,email: str,subject: str,content: str,expires_at: datetime) -> None:
        raise RuntimeError('模拟邮件入队失败')

    monkeypatch.setattr(service.notifications,'enqueue_notice',fail)
    with pytest.raises(RuntimeError):
        service.managed(cid,pid,operator,DecisionForm(decision='accept',reason='录用',acknowledge_missing=True),etag)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT count(*) FROM paper_decisions')
            assert cursor.fetchone()==(0,)
    monkeypatch.setattr(service.notifications,'enqueue_notice',original)
    saved,_=service.managed(cid,pid,operator,DecisionForm(decision='reject',reason='未录用',acknowledge_missing=True),etag)
    assert saved.decision and saved.decision.published_at
    assert not saved.can_exit


def test_exit_permissions_and_history(environment: TestEnvironment) -> None:
    app,client,database,operator=environment
    cid,pid,users,tasks=ready(environment)
    finish_review(environment,pid,users[0],tasks[0])
    service=app.state.decision_service
    _,etag=service.managed(cid,pid,operator)
    with pytest.raises(BusinessError): service.managed(cid,pid,users[0])
    with pytest.raises(BusinessError): service.managed(cid+100,pid,operator)
    with pytest.raises(BusinessError): service.author(pid,users[0])
    service.managed(cid,pid,operator,DecisionForm(decision='accept',reason='录用',acknowledge_missing=True),etag)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET special_decision_publish_at=clock_timestamp()-INTERVAL '1 second' WHERE id=%s",(pid,))
    saved,etag=service.managed(cid,pid,operator)
    assert saved.decision and saved.decision.published_at
    exited,version=service.managed(cid,pid,operator,expected_etag=etag,exit_reason='作者申请退出')
    assert exited.exited_at and exited.exit_reason=='作者申请退出' and exited.decision==saved.decision
    repeated,_=service.managed(cid,pid,operator,expected_etag=etag,exit_reason='重复请求不覆盖')
    assert repeated==exited
    assert client.get(f'/api/papers/{pid}/decision').json()['exit_reason']=='作者申请退出'
    assert app.state.review_task_service.list_tasks(users[0],1,10).items[0].stopped


def test_decision_scheduler_and_withdrawal_uses_effective_time(environment: TestEnvironment) -> None:
    app,_,database,operator=environment
    cid,pid,users,tasks=ready(environment)
    finish_review(environment,pid,users[0],tasks[0])
    service=app.state.decision_service
    _,etag=service.managed(cid,pid,operator)
    service.managed(cid,pid,operator,DecisionForm(decision='accept',reason='录用',acknowledge_missing=True),etag)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET special_decision_publish_at=clock_timestamp()-INTERVAL '1 second' WHERE id=%s",(pid,))
    # 论文特例时间已到，不能借会议默认的更晚时间撤稿。
    assert not app.state.paper_service.get_owned(pid,operator).can_withdraw
    stop=Event()
    with ThreadPoolExecutor(max_workers=1) as executor:
        future=executor.submit(poll_deadlines,app.state.paper_lifecycle_service,stop,0.02,None,None,service)
        try:
            row=None
            for _ in range(100):
                with database.transaction() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute('SELECT published_at FROM paper_decisions WHERE paper_id=%s',(pid,))
                        row=cursor.fetchone()
                if row and row[0]: break
                stop.wait(0.02)
            assert row and row[0]
        finally:
            stop.set(); future.result(timeout=10)
