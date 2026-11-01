from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from io import BytesIO
import pytest
from fastapi.testclient import TestClient
from psycopg2.extensions import connection as DatabaseConnection
from app.core.errors import BusinessError
from app.modules.decisions.schemas import DecisionForm
from app.modules.finals.schemas import FinalSubmit, FinalCheckInput
from test_auth import environment, TestEnvironment, ORIGIN, OLD
from test_decisions import ready, finish_review
from test_paper_files import pdf, archive
from test_review_workspace import make_mail_due
from test_mail import FakeSender, make_worker


def accepted(environment: TestEnvironment) -> tuple[int, int, list[int]]:
    """生成已发布录用结果且定稿尚未截止的论文。"""
    app, _, database, operator = environment
    cid, pid, users, tasks = ready(environment)
    finish_review(environment, pid, users[0], tasks[0])
    _, version = app.state.decision_service.managed(cid, pid, operator)
    app.state.decision_service.managed(cid, pid, operator, DecisionForm(decision='accept', reason='录用', acknowledge_missing=True), version)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET special_decision_publish_at=clock_timestamp()-INTERVAL '2 seconds' WHERE id=%s", (pid,))
    app.state.decision_service.check_due()
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE email_tasks SET status='cancelled',payload_ciphertext=NULL WHERE status<>'sent'")
    return cid, pid, users


def form_for(environment: TestEnvironment, pid: int) -> FinalSubmit:
    """使用真实PDF和ZIP上传形成定稿提交表单。"""
    app, _, _, operator = environment
    service = app.state.final_service
    state = service.read(pid, operator)
    body = service.upload(pid, operator, 'body', 'final.pdf', BytesIO(pdf()))
    attachment = service.upload(pid, operator, 'attachment', 'extra.zip', BytesIO(archive()))
    return FinalSubmit(**state.content.model_dump(exclude={'body_file_id','attachment_file_ids'}),
        body_file_id=body.id, attachment_file_ids=[attachment.id], expected_version=state.content_version)


def test_final_submit_return_resubmit_pass(environment: TestEnvironment) -> None:
    app, client, database, operator = environment
    cid, pid, users = accepted(environment)
    service = app.state.final_service
    original = app.state.paper_service.get_owned(pid, operator)
    form = form_for(environment, pid)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: service.submit(pid, operator, form), range(2)))
    assert responses[0] == responses[1]
    state = responses[0]
    assert state.status == 'pending' and not state.can_submit and state.can_check
    assert state.authors == original.authors and state.affiliations == original.affiliations
    with pytest.raises(BusinessError): service.submit(pid, operator, form.model_copy(update={'expected_version':1,'title_zh':'不能改'}))
    with pytest.raises(BusinessError): service.upload(pid, operator, 'body', 'final.pdf', BytesIO(pdf()))
    returned = service.check(cid, pid, operator, FinalCheckInput(expected_version=1, result='return', comment='请补充说明'))
    assert returned.can_submit and returned.status == 'returned'
    assert service.check(cid,pid,operator,FinalCheckInput(expected_version=1,result='return',comment='请补充说明')) == returned
    # 退回后可以重新确认相同内容；重交是一轮新的待检查。
    second = service.submit(pid, operator, form.model_copy(update={'expected_version':1}))
    assert second.content_version == 2 and second.status == 'pending'
    with pytest.raises(BusinessError): service.check(cid,pid,operator,FinalCheckInput(expected_version=1,result='pass'))
    passed = service.check(cid,pid,operator,FinalCheckInput(expected_version=2,result='pass'))
    assert passed.status == 'passed' and not passed.can_submit and not passed.can_check
    assert len(passed.checks) == 2
    with pytest.raises(BusinessError): service.check(cid,pid,operator,FinalCheckInput(expected_version=2,result='return',comment='再次退回'))
    assert app.state.paper_service.get_owned(pid,operator).body_file_id == original.body_file_id
    assert client.get(f'/api/papers/{pid}/final/checks').json()[0]['result'] == 'pass'
    assert client.get(f'/api/files/{form.body_file_id}/content').status_code == 200
    with TestClient(app) as reviewer:
        reviewer.post('/api/auth/login',headers=ORIGIN,json={'email':'a@example.com','password':OLD})
        assert reviewer.get(f'/api/papers/{pid}/final').status_code == 404
        assert reviewer.get(f'/api/manage/conferences/{cid}/papers/{pid}/final').status_code == 404
        assert reviewer.get(f'/api/files/{form.body_file_id}/content').status_code == 403


def test_final_deadline_and_revision_window(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    app, _, database, operator = environment
    cid, pid, _ = accepted(environment)
    service = app.state.final_service
    form = form_for(environment,pid)
    state = service.read(pid,operator)
    current = state.due_at
    def clock(connection: DatabaseConnection) -> datetime:
        return current
    monkeypatch.setattr(service.database,'now',clock)
    with pytest.raises(BusinessError): service.submit(pid,operator,form)
    current -= timedelta(microseconds=1)
    service.submit(pid,operator,form)
    current = state.due_at + timedelta(seconds=1)
    with pytest.raises(BusinessError) as missing:
        service.check(cid,pid,operator,FinalCheckInput(expected_version=1,result='return',comment='修改'))
    assert missing.value.code == 'REVISION_DUE_REQUIRED'
    with pytest.raises(BusinessError):
        service.check(cid,pid,operator,FinalCheckInput(expected_version=1,result='return',comment='修改',special_revision_due_at=current))
    due = current + timedelta(days=2)
    returned = service.check(cid,pid,operator,FinalCheckInput(expected_version=1,result='return',comment='修改',special_revision_due_at=due))
    assert returned.due_at == due and returned.can_submit
    current = due
    with pytest.raises(BusinessError): service.submit(pid,operator,form.model_copy(update={'expected_version':1}))
    current -= timedelta(microseconds=1)
    assert service.submit(pid,operator,form.model_copy(update={'expected_version':1})).status == 'pending'


def test_final_routes_validation_and_file_ownership(environment: TestEnvironment) -> None:
    app, client, database, operator = environment
    cid, pid, users = accepted(environment)
    url = f'/api/papers/{pid}/final'
    headers = {**ORIGIN,'X-CSRF-Token':client.get('/api/auth/session').json()['csrf_token']}
    form = form_for(environment,pid)
    data = form.model_dump()
    assert client.put(url,headers=ORIGIN,json=data).status_code == 403
    assert client.put(url,headers=headers,json={**data,'body_file_id':None}).status_code == 422
    assert client.put(url,headers=headers,json={**data,'authors':[]}).status_code == 422
    assert client.put(url,headers=headers,json={**data,'title_zh':' '}).status_code == 422
    original = app.state.paper_service.get_owned(pid,operator)
    assert client.put(url,headers=headers,json={**data,'body_file_id':original.body_file_id}).status_code == 409
    alien = app.state.file_service.store_upload(users[0],'other.pdf',BytesIO(pdf()),'body')
    assert client.put(url,headers=headers,json={**data,'body_file_id':alien.id}).status_code == 403
    assert client.put(url,headers=headers,json=data).status_code == 200
    check_url = f'/api/manage/conferences/{cid}/papers/{pid}/final/checks'
    assert client.post(check_url,headers=ORIGIN,json={'expected_version':1,'result':'pass'}).status_code == 403
    assert client.post(check_url,headers=headers,json={'expected_version':1,'result':'return'}).status_code == 422
    assert client.post(check_url,headers=headers,json={'expected_version':1,'result':'pass'}).status_code == 200
    assert client.get(f'/api/manage/conferences/{cid+100}/papers/{pid}/final').status_code == 404


def test_final_return_mail_rollback_and_cancellation(environment: TestEnvironment,monkeypatch: pytest.MonkeyPatch) -> None:
    app, _, database, operator = environment
    cid,pid,_ = accepted(environment)
    service = app.state.final_service
    form = form_for(environment,pid)
    service.submit(pid,operator,form)
    original = service.notifications.enqueue_notice
    def fail(connection: DatabaseConnection,event_key: str,notification_id: int,email: str,subject: str,content: str,expires_at: datetime) -> None:
        raise RuntimeError('模拟邮件入队失败')
    monkeypatch.setattr(service.notifications,'enqueue_notice',fail)
    check = FinalCheckInput(expected_version=1,result='return',comment='补充材料')
    with pytest.raises(RuntimeError): service.check(cid,pid,operator,check)
    assert service.read(pid,operator).status == 'pending' and not service.read(pid,operator).checks
    monkeypatch.setattr(service.notifications,'enqueue_notice',original)
    service.check(cid,pid,operator,check)
    make_mail_due(environment)
    sender = FakeSender()
    assert make_worker(environment,sender).run_once() and len(sender.messages) == 1
    service.submit(pid,operator,form.model_copy(update={'expected_version':1}))
    service.check(cid,pid,operator,check.model_copy(update={'expected_version':2}))
    service.submit(pid,operator,form.model_copy(update={'expected_version':2}))
    make_mail_due(environment)
    assert make_worker(environment,sender).run_once() and len(sender.messages) == 1
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM notifications WHERE message_type='final_returned'")
            assert cursor.fetchone() == (2,)


def test_final_exit_and_file_replacement(environment: TestEnvironment) -> None:
    app, _, database, operator = environment
    cid,pid,_ = accepted(environment)
    service = app.state.final_service
    first = form_for(environment,pid)
    service.submit(pid,operator,first)
    service.check(cid,pid,operator,FinalCheckInput(expected_version=1,result='return',comment='更换文件'))
    second = form_for(environment,pid)
    service.submit(pid,operator,second)
    with database.transaction() as connection:
        old = app.state.file_service.repository.find(connection,int(first.body_file_id))
        assert old and old.cleanup_after
        assert not app.state.file_service.repository.has_references(connection,int(first.body_file_id))
        assert app.state.file_service.repository.has_references(connection,int(second.body_file_id))
    _,etag = app.state.decision_service.managed(cid,pid,operator)
    app.state.decision_service.managed(cid,pid,operator,expected_etag=etag,exit_reason='退出')
    assert not service.read(pid,operator).can_submit and not service.read(pid,operator).can_check
    with pytest.raises(BusinessError): service.check(cid,pid,operator,FinalCheckInput(expected_version=2,result='pass'))


def test_final_check_concurrent_results(environment: TestEnvironment) -> None:
    app,_,_,operator = environment
    cid,pid,_ = accepted(environment)
    service = app.state.final_service
    service.submit(pid,operator,form_for(environment,pid))
    def check(result: str) -> str:
        form = FinalCheckInput.model_validate({'expected_version':1,'result':result,'comment':'检查意见'})
        try:
            return service.check(cid,pid,operator,form).status
        except BusinessError as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(check,['pass','return']))
    assert results.count('FINAL_CHECK_LOCKED') == 1
    assert len(service.read(pid,operator).checks) == 1
