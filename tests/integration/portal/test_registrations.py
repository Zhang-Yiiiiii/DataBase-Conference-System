import csv
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import StringIO

import pytest
from psycopg2.extensions import connection as DatabaseConnection

from app.core.errors import BusinessError
from app.modules.registrations.schemas import RegistrationForm
from tests.helpers.auth import ORIGIN, TestEnvironment
from tests.helpers.portal import prepare_publication


def ready(environment: TestEnvironment) -> tuple[int, RegistrationForm]:
    """创建报名开放的会议，参会日期由实际会议日期生成。"""
    app, _, database, operator = environment
    cid, _, _ = prepare_publication(environment)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""UPDATE conferences SET is_published=TRUE,published_at=clock_timestamp(),
                registration_opens_at=clock_timestamp()-INTERVAL '1 day',registration_due_at=clock_timestamp()+INTERVAL '2 days',
                starts_at=clock_timestamp()+INTERVAL '10 days',ends_at=clock_timestamp()+INTERVAL '12 days' WHERE id=%s""",(cid,))
    state, _ = app.state.registration_service.process(cid,operator)
    assert state.conference_start_date and state.conference_end_date
    return cid, RegistrationForm(name='参会学生',email='learner@example.com',phone='13800000000',institution='测试大学',department='计算机学院',
        attendance_start_date=state.conference_start_date,attendance_end_date=state.conference_end_date)


def test_registration_lifecycle_snapshot_and_notifications(environment: TestEnvironment) -> None:
    app, client, database, operator = environment
    cid,form = ready(environment)
    service = app.state.registration_service
    state,version = service.process(cid,operator)
    assert state.state == 'not_registered' and state.can_edit
    first,version = service.process(cid,operator,form,version)
    assert first.record and first.record.status == 'active'
    unchanged,same_version = service.process(cid,operator,form,version)
    assert (unchanged,same_version) == (first,version)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET name='个人资料新姓名' WHERE id=%s",(operator,))
    assert service.process(cid,operator)[0].record.name == '参会学生'
    modified,version = service.process(cid,operator,form.model_copy(update={'phone':'13900000000'}),version)
    cancelled,cancel_version = service.process(cid,operator,expected_etag=version,cancel=True)
    assert cancelled.record and cancelled.record.cancelled_at
    assert service.process(cid,operator,expected_etag=version,cancel=True)[0] == cancelled
    restored,version = service.process(cid,operator,form,cancel_version)
    assert restored.record and restored.record.cancelled_at is None
    assert restored.record.created_at == first.record.created_at
    with pytest.raises(BusinessError): service.process(cid,operator,expected_etag=cancel_version,cancel=True)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM notifications WHERE message_type='registration_confirmed'")
            assert cursor.fetchone() == (2,)
            cursor.execute('SELECT count(*) FROM papers')
            assert cursor.fetchone() == (0,)
    assert client.get('/api/me/registrations').json()['total'] == 1
    assert service.list_records(operator,1,10,cid).active_count == 1


def test_registration_window_dates_and_admin_override(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    app, _, _, operator = environment
    cid,form = ready(environment)
    service = app.state.registration_service
    state,version = service.process(cid,operator)
    assert state.registration_opens_at and state.registration_due_at
    current = state.registration_opens_at - timedelta(microseconds=1)
    def clock(connection: DatabaseConnection) -> datetime:
        return current
    monkeypatch.setattr(service.database,'now',clock)
    with pytest.raises(BusinessError): service.process(cid,operator,form,version)
    current = state.registration_opens_at
    _,version = service.process(cid,operator,form,version)
    current = state.registration_due_at
    with pytest.raises(BusinessError): service.process(cid,operator,form,version)
    with pytest.raises(BusinessError): service.process(cid,operator,expected_etag=version,cancel=True)
    managed,new_version = service.process(cid,operator,form.model_copy(update={'name':'管理员更正'}),version,admin_id=operator)
    assert managed.record and managed.record.name == '管理员更正' and not managed.can_edit
    with pytest.raises(BusinessError):
        service.process(cid,operator,form.model_copy(update={'attendance_start_date':form.attendance_start_date-timedelta(days=1)}),new_version,admin_id=operator)


def test_registration_concurrency_and_transaction(environment: TestEnvironment,monkeypatch: pytest.MonkeyPatch) -> None:
    app,_,_,operator = environment
    cid,form = ready(environment)
    service = app.state.registration_service
    _,version = service.process(cid,operator)
    def save(_: int) -> str:
        try:
            return service.process(cid,operator,form,version)[0].state
        except BusinessError as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save,range(2))) == ['REGISTRATION_CONFLICT','active']
    _,version = service.process(cid,operator)
    original = service.repository.save
    def fail(connection: DatabaseConnection,conference_id: int,user_id: int,data: RegistrationForm,status: str,now: datetime,current: object) -> None:
        original(connection,conference_id,user_id,data,status,now,current)
        raise RuntimeError('模拟事务中断')
    monkeypatch.setattr(service.repository,'save',fail)
    with pytest.raises(RuntimeError): service.process(cid,operator,expected_etag=version,cancel=True)
    assert service.process(cid,operator)[0].state == 'active'


def test_registration_routes_filter_export_and_permissions(environment: TestEnvironment) -> None:
    app,client,database,operator = environment
    cid,form = ready(environment)
    url = f'/api/conferences/{cid}/me/registration'
    state = client.get(url)
    headers = {**ORIGIN,'X-CSRF-Token':client.get('/api/auth/session').json()['csrf_token'],'If-Match':state.headers['etag']}
    data = form.model_dump(mode='json')
    assert client.put(url,headers=ORIGIN,json=data).status_code == 403
    assert client.put(url,headers=headers,json={**data,'name':' '}).status_code == 422
    assert client.put(url,headers=headers,json={**data,'user_id':'999'}).status_code == 422
    saved = client.put(url,headers=headers,json={**data,'name':'=SUM(1,2)','remarks':'逗号,与换行\n内容'})
    assert saved.status_code == 200
    base = f'/api/manage/conferences/{cid}/registrations'
    page = client.get(base+'?status=active&page_size=1').json()
    assert page['total'] == 1 and page['active_count'] == 1
    assert client.get(base+'?page=2&page_size=1').json()['items'] == []
    exported = client.get(base+'/export?status=active')
    assert exported.status_code == 200 and exported.content.startswith(b'\xef\xbb\xbf')
    rows = list(csv.reader(StringIO(exported.content.decode('utf-8-sig'))))
    assert rows[1][0] == "'=SUM(1,2)" and rows[1][7] == '逗号,与换行\n内容'
    headers['If-Match'] = saved.headers['etag']
    assert client.request('DELETE',url,headers=headers,json={}).status_code == 204
    assert client.get(base+'?status=active').json()['total'] == 0
    assert client.get(base+'?status=cancelled').json()['active_count'] == 0
    assert len(list(csv.reader(StringIO(client.get(base+'/export?status=active').content.decode('utf-8-sig'))))) == 1
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM conference_admins WHERE conference_id=%s AND user_id=%s',(cid,operator))
    assert client.get(base).status_code == 404
    assert client.get(base+'/export').status_code == 404
    assert client.get(url).status_code == 200


def test_registration_unpublished_and_timezone(environment: TestEnvironment) -> None:
    app,_,database,operator = environment
    cid,form = ready(environment)
    service = app.state.registration_service
    _,version = service.process(cid,operator)
    service.process(cid,operator,form,version)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE conferences SET is_published=FALSE WHERE id=%s',(cid,))
    state,_ = service.process(cid,operator)
    assert state.state == 'active' and not state.can_edit
    with pytest.raises(BusinessError): service.process(cid,operator+100)
    assert service.local_date(datetime.fromisoformat('2030-12-01T18:00:00+00:00')).isoformat() == '2030-12-02'
