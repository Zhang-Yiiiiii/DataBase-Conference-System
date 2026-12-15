from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from psycopg2.extensions import connection as DatabaseConnection

from app.core.errors import BusinessError
from app.modules.reviews.deadline_schemas import (
    PaperDeadlineUpdate,
    ReviewExtensionUpdate,
)
from tests.helpers.auth import OLD, ORIGIN, TestEnvironment
from tests.helpers.discussions import prepare, rebuttal_time
from tests.helpers.initial_reviews import complete


def setup(environment: TestEnvironment) -> tuple[int,int,list[int],list[int]]:
    result=prepare(environment)
    rebuttal_time(environment,result[0])
    return result


def extension_data(environment: TestEnvironment) -> ReviewExtensionUpdate:
    """设置未来补交，按48小时和24小时的精确最小间隔安排后续时间。"""
    with environment[2].transaction() as connection:
        deadline=environment[2].now(connection)+timedelta(days=1)
    reply=deadline+timedelta(hours=48)
    reassessment=reply+timedelta(hours=24)
    return ReviewExtensionUpdate(initial_review_due_at=deadline,special_rebuttal_due_at=reply,
        special_reassessment_due_at=reassessment,special_decision_publish_at=reassessment,
        special_final_due_at=reassessment+timedelta(days=2))


def test_extension_routes_and_reviewer_can_submit(environment: TestEnvironment) -> None:
    app,client,_,operator=environment
    cid,pid,users,tasks=setup(environment)
    url=f'/api/manage/conferences/{cid}/papers/{pid}/deadlines'
    read=client.get(url)
    assert read.status_code==200,read.text
    assert read.json()['tasks'][1]['submitted_at'] is None
    headers={**ORIGIN,'X-CSRF-Token':client.get('/api/auth/session').json()['csrf_token'],'If-Match':read.headers['etag']}
    route=f'/api/manage/conferences/{cid}/review-tasks/{tasks[1]}/extension'
    data=extension_data(environment)
    payload=data.model_dump(mode='json')
    assert client.put(route,json=payload,headers=ORIGIN).status_code==403
    assert client.put(route,json=payload|{'initial_review_due_at':'2026-12-01T12:00:00'},headers=headers).status_code==422
    assert client.put(route,json=payload|{'paper_id':pid},headers=headers).status_code==422
    before,etag=app.state.initial_review_service.read(tasks[1],users[1])
    assert not before.can_edit
    saved=client.put(route,json=payload,headers=headers)
    assert saved.status_code==200,saved.text
    body=saved.json()
    assert [task['id'] for task in body['tasks']]==[str(t) for t in tasks]
    assert body['tasks'][1]['effective_due_at']==payload['initial_review_due_at'].replace('+00:00','Z')
    assert body['defaults']==read.json()['defaults']
    assert client.put(route,json=payload,headers=headers).status_code==409
    current,new_etag=app.state.initial_review_service.read(tasks[1],users[1])
    assert current.can_edit and new_etag!=etag
    assert app.state.initial_review_service.save(tasks[1],users[1],complete(),new_etag,True)[0].status=='submitted'
    state,version=app.state.paper_deadline_service.read(cid,pid,operator)
    with pytest.raises(BusinessError) as submitted:
        app.state.paper_deadline_service.save(cid,operator,data,version,task_id=tasks[1])
    assert submitted.value.code=='EXTENSION_UNAVAILABLE'
    # 新回复期限被讨论模块直接采用，原初审和讨论内容不重写。
    assert app.state.discussion_service.paper_reviews(pid,operator).due_at==data.special_rebuttal_due_at


def test_permission_default_reset_and_time_validation(environment: TestEnvironment) -> None:
    app,_,_,operator=environment
    cid,pid,users,tasks=setup(environment)
    service=app.state.paper_deadline_service
    state,etag=service.read(cid,pid,operator)
    with TestClient(app) as reviewer:
        reviewer.post('/api/auth/login',headers=ORIGIN,json={'email':'a@example.com','password':OLD})
        assert reviewer.get(f'/api/manage/conferences/{cid}/papers/{pid}/deadlines').status_code==404
    with pytest.raises(BusinessError):
        service.read(cid+100,pid,operator)
    data=PaperDeadlineUpdate(special_final_due_at=state.defaults.final_due_at+timedelta(days=1))
    saved,version=service.save(cid,operator,data,etag,paper_id=pid)
    reset,_=service.save(cid,operator,PaperDeadlineUpdate(),version,paper_id=pid)
    assert reset.effective==state.defaults and reset.overrides.special_final_due_at is None
    _,etag=service.read(cid,pid,operator)
    bad=extension_data(environment)
    assert bad.special_rebuttal_due_at is not None and bad.special_reassessment_due_at is not None
    cases=[bad.model_copy(update={'special_rebuttal_due_at':bad.special_rebuttal_due_at-timedelta(microseconds=1)}),
           bad.model_copy(update={'special_reassessment_due_at':bad.special_reassessment_due_at-timedelta(microseconds=1)}),
           bad.model_copy(update={'special_decision_publish_at':bad.special_reassessment_due_at-timedelta(microseconds=1)}),
           bad.model_copy(update={'special_final_due_at':bad.special_decision_publish_at}),
           bad.model_copy(update={'initial_review_due_at':state.initial_review_due_at})]
    for invalid in cases:
        with pytest.raises(BusinessError):
            service.save(cid,operator,invalid,etag,task_id=tasks[1])
    assert service.read(cid,pid,operator)[1]==etag


def test_rollback_and_concurrent_versions(environment: TestEnvironment,monkeypatch: pytest.MonkeyPatch) -> None:
    app,_,_,operator=environment
    cid,pid,_,tasks=setup(environment)
    service=app.state.paper_deadline_service
    before,etag=service.read(cid,pid,operator)
    data=extension_data(environment)
    original=service.repository.save_paper

    def fail(connection: DatabaseConnection,paper_id: int,form: PaperDeadlineUpdate) -> None:
        original(connection,paper_id,form)
        raise RuntimeError('模拟保存失败')

    monkeypatch.setattr(service.repository,'save_paper',fail)
    with pytest.raises(RuntimeError):
        service.save(cid,operator,data,etag,task_id=tasks[1])
    assert service.read(cid,pid,operator)==(before,etag)
    monkeypatch.setattr(service.repository,'save_paper',original)

    def save_once(_: int) -> str:
        try:
            service.save(cid,operator,data,etag,task_id=tasks[1])
            return 'saved'
        except BusinessError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(save_once,range(2)))==['DEADLINES_CONFLICT','saved']


def test_submit_race_and_other_tasks_deadline(environment: TestEnvironment) -> None:
    app,_,database,operator=environment
    cid,pid,users,tasks=setup(environment)
    service=app.state.paper_deadline_service
    # 另一项未交任务已有更晚补交期限，新配置必须同时为它留出回复时间。
    data=extension_data(environment)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM initial_reviews WHERE task_id=%s',(tasks[0],))
            cursor.execute('UPDATE review_tasks SET initial_review_due_at=%s WHERE id=%s',(data.initial_review_due_at+timedelta(days=1),tasks[0]))
    _,etag=service.read(cid,pid,operator)
    with pytest.raises(BusinessError) as other:
        service.save(cid,operator,data,etag,task_id=tasks[1])
    assert other.value.code=='INVALID_DEADLINES'
    # 读完管理页面后审稿人先提交，旧版本不能再给这项任务补交。
    _,review_etag=app.state.initial_review_service.read(tasks[0],users[0])
    app.state.initial_review_service.save(tasks[0],users[0],complete(),review_etag,True)
    with pytest.raises(BusinessError) as stale:
        service.save(cid,operator,data,etag,task_id=tasks[0])
    assert stale.value.code=='DEADLINES_CONFLICT'


def test_decision_lock_final_extension_and_withdrawal(environment: TestEnvironment) -> None:
    app,_,database,operator=environment
    cid,pid,_,tasks=setup(environment)
    service=app.state.paper_deadline_service
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO paper_decisions(paper_id,decision,reason,confirmed_by,confirmed_at,published_at) VALUES (%s,'accept','通过',%s,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",(pid,operator))
    state,etag=service.read(cid,pid,operator)
    assert not state.can_edit_review and state.can_edit_final
    with pytest.raises(BusinessError) as locked:
        service.save(cid,operator,extension_data(environment),etag,task_id=tasks[1])
    assert locked.value.code=='DEADLINES_LOCKED'
    saved,etag=service.save(cid,operator,PaperDeadlineUpdate(special_final_due_at=state.effective.final_due_at+timedelta(days=1)),etag,paper_id=pid)
    assert saved.effective.final_due_at>state.effective.final_due_at
    with pytest.raises(BusinessError):
        service.save(cid,operator,PaperDeadlineUpdate(),etag,paper_id=pid)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET withdrawn_at=clock_timestamp(),withdrawal_reason='停止测试' WHERE id=%s",(pid,))
    stopped,etag=service.read(cid,pid,operator)
    assert not stopped.can_edit_final
    with pytest.raises(BusinessError) as withdrawn:
        service.save(cid,operator,stopped.overrides,etag,paper_id=pid)
    assert withdrawn.value.code=='DEADLINES_LOCKED'


def test_adjusting_short_window_allows_publication(environment: TestEnvironment) -> None:
    app,_,database,operator=environment
    cid,pid,_,_=setup(environment)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET special_rebuttal_due_at=clock_timestamp()+INTERVAL '1 day' WHERE id=%s",(pid,))
    assert app.state.review_publication_service.check_due()==0
    service=app.state.paper_deadline_service
    _,etag=service.read(cid,pid,operator)
    source=extension_data(environment)
    data=PaperDeadlineUpdate.model_validate({field:getattr(source,field) for field in PaperDeadlineUpdate.model_fields})
    service.save(cid,operator,data,etag,paper_id=pid)
    assert app.state.review_publication_service.check_due()==1
