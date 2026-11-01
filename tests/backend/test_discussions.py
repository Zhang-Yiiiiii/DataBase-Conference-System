from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta
from threading import Event
import pytest
from fastapi.testclient import TestClient
from psycopg2.extensions import connection as DatabaseConnection
from app.core.errors import BusinessError
from app.modules.reviews.discussion_schemas import ReplyCreate
from app.modules.papers.scheduler import poll_deadlines
from test_auth import environment,TestEnvironment,ORIGIN,OLD
from test_initial_reviews import complete
from test_review_workspace import published,open_time,make_mail_due
from test_mail import FakeSender,make_worker


def prepare(environment: TestEnvironment) -> tuple[int,int,list[int],list[int]]:
    """一份已提交初审，一份草稿，尚未进入回复阶段。"""
    app,_,_,_=environment
    cid,pid,users,tasks=published(environment)
    open_time(environment,cid)
    for index,task in enumerate(tasks):
        _,etag=app.state.initial_review_service.read(task,users[index])
        app.state.initial_review_service.save(task,users[index],complete(),etag,submit=index==0)
    return cid,pid,users,tasks


def rebuttal_time(environment: TestEnvironment,cid: int) -> None:
    """推进到回复阶段，保留三天回复时间。"""
    with environment[2].transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""UPDATE conferences SET initial_review_due_at=clock_timestamp()-INTERVAL '30 minutes',
                rebuttal_starts_at=clock_timestamp()-INTERVAL '10 minutes',rebuttal_due_at=clock_timestamp()+INTERVAL '3 days',
                reassessment_due_at=clock_timestamp()+INTERVAL '5 days',decision_publish_at=clock_timestamp()+INTERVAL '6 days',
                final_due_at=clock_timestamp()+INTERVAL '10 days' WHERE id=%s""",(cid,))


def test_publish_anonymity_roles_and_replies(environment: TestEnvironment) -> None:
    app,author,database,operator=environment
    cid,pid,users,tasks=prepare(environment)
    service=app.state.discussion_service
    assert app.state.review_publication_service.check_due()==0
    assert service.paper_reviews(pid,operator).items==[]
    assert len(service.paper_reviews(pid,operator,cid).items)==1
    with pytest.raises(BusinessError):
        service.discussion(tasks[0],users[0])
    rebuttal_time(environment,cid)
    visible=author.get(f'/api/papers/{pid}/reviews')
    assert visible.status_code==200 and visible.json()['received_count']==1
    assert visible.json()['expected_count']==2
    assert 'reviewer_id' not in visible.text and 'email' not in visible.text
    assert not app.state.initial_review_service.read(tasks[0],users[0])[0].can_edit
    url=f'/api/review-tasks/{tasks[0]}/replies'
    headers={**ORIGIN,'X-CSRF-Token':author.get('/api/auth/session').json()['csrf_token']}
    assert author.post(url,json={'content':'问题说明'},headers=ORIGIN).status_code==403
    for payload in ({'content':'  '},{'content':'x'*5001},{'content':'回复','sender_id':users[0]}):
        assert author.post(url,json=payload,headers=headers).status_code==422
    posted=author.post(url,json={'content':'  我们补充了分析。  '},headers=headers)
    assert posted.status_code==201 and posted.json()['items'][0]['role']=='author'
    with TestClient(app) as reviewer:
        login=reviewer.post('/api/auth/login',headers=ORIGIN,json={'email':'a@example.com','password':OLD})
        rheaders={**ORIGIN,'X-CSRF-Token':login.json()['csrf_token']}
        response=reviewer.post(url,json={'content':'请进一步解释参数选择。'},headers=rheaders)
        assert response.status_code==201 and response.json()['items'][-1]['role']=='reviewer'
        assert 'sender_id' not in response.text and 'reviewer_id' not in response.text and 'email' not in response.text
        assert reviewer.get(f'/api/papers/{pid}/reviews').status_code==404
        assert reviewer.put(url,json={'content':'改写'},headers=rheaders).status_code==405
        assert reviewer.delete(url,headers=rheaders).status_code==405
    assert author.get(url).json()['total']==2
    assert len(author.get(url+'?page_size=1&page=2').json()['items'])==1
    with pytest.raises(BusinessError) as denied:
        service.discussion(tasks[0],users[1])
    assert denied.value.status_code==404
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('INSERT INTO conference_admins(conference_id,user_id) VALUES (%s,%s)',(cid,users[1]))
    assert not service.discussion(tasks[0],users[1]).can_reply
    with pytest.raises(BusinessError):
        service.discussion(tasks[0],users[1],reply=ReplyCreate(content='管理员不能回复'))


def test_publication_concurrent_notifications_and_mail(environment: TestEnvironment) -> None:
    app,_,database,operator=environment
    cid,pid,users,tasks=prepare(environment)
    rebuttal_time(environment,cid)
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sum(executor.map(lambda _:app.state.review_publication_service.check_due(),range(2)))==1
    assert app.state.review_publication_service.check_due()==0
    before=app.state.discussion_service.paper_reviews(pid,operator).items[0].published_at
    assert app.state.discussion_service.paper_reviews(pid,operator).items[0].published_at==before
    messages=app.state.inbox_service.list_messages(operator,1,20)
    assert messages.total==1
    make_mail_due(environment)
    sender=FakeSender()
    worker=make_worker(environment,sender)
    assert worker.run_once() and not worker.run_once()
    assert sender.messages[0][0]=='learner@example.com'
    # 补交第二份初审时只发布新意见，不重复发送论文开放通知。
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE review_tasks SET initial_review_due_at=clock_timestamp()+INTERVAL '1 day' WHERE id=%s",(tasks[1],))
    _,etag=app.state.initial_review_service.read(tasks[1],users[1])
    app.state.initial_review_service.save(tasks[1],users[1],complete(),etag,True)
    assert app.state.review_publication_service.check_due()==1
    assert app.state.inbox_service.list_messages(operator,1,20).total==1
    assert len(app.state.discussion_service.paper_reviews(pid,operator).items)==2


def test_short_window_reminder_and_atomic_rollback(environment: TestEnvironment,monkeypatch: pytest.MonkeyPatch) -> None:
    app,_,database,operator=environment
    cid,pid,_,_=prepare(environment)
    rebuttal_time(environment,cid)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET special_rebuttal_due_at=clock_timestamp()+INTERVAL '1 day' WHERE id=%s",(pid,))
    assert app.state.review_publication_service.check_due()==0
    assert app.state.review_publication_service.check_due()==0
    assert app.state.inbox_service.list_messages(operator,1,20).total==1
    assert not app.state.discussion_service.paper_reviews(pid,operator).items
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET special_rebuttal_due_at=clock_timestamp()+INTERVAL '4 days' WHERE id=%s",(pid,))
    notifications=app.state.review_publication_service.notifications
    original=notifications.enqueue_notice

    def fail(connection: DatabaseConnection,event_key: str,notification_id: int,email: str,subject: str,content: str,expires_at: datetime) -> None:
        raise RuntimeError('模拟通知入队失败')

    monkeypatch.setattr(notifications,'enqueue_notice',fail)
    with pytest.raises(RuntimeError):
        app.state.review_publication_service.check_due()
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT count(*) FROM initial_reviews WHERE published_at IS NOT NULL')
            assert cursor.fetchone()==(0,)
    monkeypatch.setattr(notifications,'enqueue_notice',original)
    assert app.state.review_publication_service.check_due()==1


def test_reply_exact_deadline_and_withdrawal(environment: TestEnvironment,monkeypatch: pytest.MonkeyPatch) -> None:
    app,_,_,operator=environment
    cid,pid,users,tasks=prepare(environment)
    rebuttal_time(environment,cid)
    service=app.state.discussion_service
    opened=service.discussion(tasks[0],operator)
    original=service.database.now
    current=opened.due_at-timedelta(microseconds=1)

    def clock(connection: DatabaseConnection) -> datetime:
        return current

    monkeypatch.setattr(service.database,'now',clock)
    assert service.discussion(tasks[0],operator,reply=ReplyCreate(content='截止前回复')).total==1
    current=opened.due_at
    with pytest.raises(BusinessError) as late:
        service.discussion(tasks[0],users[0],reply=ReplyCreate(content='截止时回复'))
    assert late.value.code=='DISCUSSION_LOCKED'
    assert service.discussion(tasks[0],operator).total==1
    monkeypatch.setattr(service.database,'now',original)
    paper=app.state.paper_service.get_owned(pid,operator)
    app.state.paper_lifecycle_service.close(pid,operator,f'"{paper.updated_at.isoformat()}"','撤稿测试')
    assert not service.discussion(tasks[0],users[0]).can_reply
    assert service.discussion(tasks[0],operator).total==1
    make_mail_due(environment)
    sender=FakeSender()
    assert make_worker(environment,sender).run_once() and not sender.messages


def test_background_publication(environment: TestEnvironment) -> None:
    app,_,database,_=environment
    cid,_,_,_=prepare(environment)
    rebuttal_time(environment,cid)
    stop=Event()
    with ThreadPoolExecutor(max_workers=1) as executor:
        future=executor.submit(poll_deadlines,app.state.paper_lifecycle_service,stop,0.02,None,app.state.review_publication_service)
        try:
            for _ in range(100):
                with database.transaction() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute('SELECT count(*) FROM initial_reviews WHERE published_at IS NOT NULL')
                        row=cursor.fetchone()
                if row==(1,):
                    break
                stop.wait(0.02)
            assert row==(1,)
        finally:
            stop.set()
            future.result(timeout=10)


def test_publication_48_hour_boundary(environment: TestEnvironment,monkeypatch: pytest.MonkeyPatch) -> None:
    """剩余恰好48小时允许发布，少一微秒时先提醒管理员。"""
    app,_,database,_=environment
    cid,pid,_,_=prepare(environment)
    rebuttal_time(environment,cid)
    service=app.state.review_publication_service
    with database.transaction() as connection:
        now=database.now(connection)
        with connection.cursor() as cursor:
            cursor.execute('UPDATE papers SET special_rebuttal_due_at=%s WHERE id=%s',(now+timedelta(hours=48),pid))
    current=now+timedelta(microseconds=1)

    def clock(connection: DatabaseConnection) -> datetime:
        return current

    monkeypatch.setattr(service.database,'now',clock)
    assert service.check_due()==0
    current=now
    assert service.check_due()==1
