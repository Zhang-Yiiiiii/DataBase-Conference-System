from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from psycopg2.extensions import connection as DatabaseConnection
from app.core.errors import BusinessError
from app.modules.reviews.initial_schemas import InitialReviewForm
from test_auth import environment, TestEnvironment, ORIGIN, OLD
from test_review_workspace import published, open_time


def complete() -> InitialReviewForm:
    """构造老师表格中的一份完整初审。"""
    return InitialReviewForm(topic_conformity=1,topic_coverage=1,innovation=2,integrality=3,
        literary_presentation=2,technical_depth=3,presentation_english=2,overall_organization=1,
        recommendation='accept',comments='研究问题明确，建议补充对比实验。')


def ready(environment: TestEnvironment) -> tuple[int,int,int]:
    cid, _, reviewers, task_ids = published(environment)
    open_time(environment,cid)
    return cid,reviewers[0],task_ids[0]


def test_draft_submit_edit_and_routes(environment: TestEnvironment) -> None:
    app, author, _, _ = environment
    _, _, tid = ready(environment)
    url = f'/api/review-tasks/{tid}/initial-review'
    assert author.get(url).status_code == 404
    with TestClient(app) as client:
        login = client.post('/api/auth/login',headers=ORIGIN,json={'email':'a@example.com','password':OLD})
        headers = {**ORIGIN,'X-CSRF-Token':login.json()['csrf_token']}
        initial = client.get(url)
        assert initial.status_code == 200 and initial.json()['status'] == 'not_started'
        headers['If-Match'] = initial.headers['etag']
        assert client.put(url,json={},headers=ORIGIN).status_code == 403
        assert client.put(url,json={'innovation':5},headers=headers).status_code == 422
        assert client.put(url,json={'innovation':True},headers=headers).status_code == 422
        assert client.put(url,json={'published_at':'2026-01-01'},headers=headers).status_code == 422
        assert client.put(url,json={'comments':'a'*20001},headers=headers).status_code == 422
        assert client.post(url+'/submit',json={},headers=headers).status_code == 422
        draft = client.put(url,json={'comments':'  初步意见  '},headers=headers)
        assert draft.status_code == 200 and draft.json()['status'] == 'draft'
        assert draft.json()['form']['comments'] == '初步意见'
        assert client.put(url,json={},headers=headers).status_code == 409
        headers['If-Match'] = draft.headers['etag']
        assert client.post(url+'/submit',json=complete().model_dump() | {'reject_quality':True},headers=headers).status_code == 422
        rejected = complete().model_dump() | {'recommendation':'reject'}
        assert client.post(url+'/submit',json=rejected,headers=headers).status_code == 422
        rejected['reject_quality'] = True
        submitted = client.post(url+'/submit',json=rejected,headers=headers)
        assert submitted.status_code == 200, submitted.text
        assert submitted.json()['status'] == 'submitted' and submitted.json()['published_at'] is None
        headers['If-Match'] = submitted.headers['etag']
        assert client.put(url,json={},headers=headers).status_code == 422
        edited = client.put(url,json=complete().model_dump(),headers=headers)
        assert edited.status_code == 200
        assert edited.json()['submitted_at'] == submitted.json()['submitted_at']
        assert edited.json()['status'] == 'submitted'
        assert client.get('/api/me/review-tasks').json()['items'][0]['review_status'] == 'submitted'


def test_deadline_exact_boundary_and_override(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    app, _, database, _ = environment
    _, uid, tid = ready(environment)
    service = app.state.initial_review_service
    state, etag = service.read(tid,uid)
    current_time = state.due_at - timedelta(microseconds=1)

    def clock(connection: DatabaseConnection) -> datetime:
        return current_time

    monkeypatch.setattr(service.database,'now',clock)
    _,etag = service.save(tid,uid,InitialReviewForm(comments='截止前暂存'),etag)
    current_time = state.due_at
    with pytest.raises(BusinessError) as closed:
        service.save(tid,uid,complete(),etag,True)
    assert closed.value.code == 'INITIAL_REVIEW_LOCKED'
    assert not service.read(tid,uid)[0].can_edit
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE review_tasks SET initial_review_due_at=%s WHERE id=%s',(state.due_at+timedelta(hours=1),tid))
    extended, new_etag = service.read(tid,uid)
    assert extended.can_edit and new_etag != etag
    with pytest.raises(BusinessError) as stale:
        service.save(tid,uid,complete(),etag,True)
    assert stale.value.code == 'INITIAL_REVIEW_CONFLICT'
    assert service.save(tid,uid,complete(),new_etag,True)[0].status == 'submitted'


def test_unopened_withdrawn_and_published_lock(environment: TestEnvironment) -> None:
    app, _, database, operator = environment
    cid,pid,reviewers,tasks = published(environment)
    service = app.state.initial_review_service
    with pytest.raises(BusinessError):
        service.read(tasks[0],reviewers[0])
    open_time(environment,cid)
    state,etag = service.read(tasks[0],reviewers[0])
    submitted,etag = service.save(tasks[0],reviewers[0],complete(),etag,True)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE initial_reviews SET published_at=submitted_at WHERE task_id=%s',(tasks[0],))
    assert not service.read(tasks[0],reviewers[0])[0].can_edit
    with pytest.raises(BusinessError):
        service.save(tasks[0],reviewers[0],complete(),etag)
    paper = app.state.paper_service.get_owned(pid,operator)
    app.state.paper_lifecycle_service.close(pid,operator,f'"{paper.updated_at.isoformat()}"','撤稿')
    assert not service.read(tasks[1],reviewers[1])[0].can_edit
    with pytest.raises(BusinessError):
        service.save(tasks[1],reviewers[1],complete(),service.read(tasks[1],reviewers[1])[1],True)


def test_concurrent_first_save_and_rollback(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    app, _, _, _ = environment
    _, uid,tid = ready(environment)
    service = app.state.initial_review_service
    _,etag = service.read(tid,uid)

    def save_once(_: int) -> str:
        try:
            service.save(tid,uid,InitialReviewForm(comments='暂存'),etag)
            return 'saved'
        except BusinessError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(save_once,range(2))) == ['INITIAL_REVIEW_CONFLICT','saved']
    before,etag = service.read(tid,uid)
    original = service.repository.save

    def fail(connection: DatabaseConnection, task_id: int, form: InitialReviewForm,
             submitted_at: datetime | None, now: datetime, exists: bool) -> None:
        original(connection,task_id,form,submitted_at,now,exists)
        raise RuntimeError('模拟保存后失败')

    monkeypatch.setattr(service.repository,'save',fail)
    with pytest.raises(RuntimeError):
        service.save(tid,uid,complete(),etag,True)
    assert service.read(tid,uid) == (before,etag)
