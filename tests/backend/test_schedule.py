from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import pytest
from app.core.errors import BusinessError
from app.modules.schedule.schemas import ScheduleForm
from app.modules.conferences.schemas import ConferenceTimelineUpdate
from test_auth import environment, TestEnvironment, ORIGIN
from test_portal import prepare_publication


def ready(environment: TestEnvironment) -> tuple[int,int,list[str],ScheduleForm]:
    """准备两个管理员及三份报告，两份报告由同一嘉宾主讲。"""
    app,_,database,operator = environment
    cid,_,_ = prepare_publication(environment)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE conferences SET is_published=TRUE,published_at=clock_timestamp() WHERE id=%s',(cid,))
            cursor.execute("INSERT INTO users(email,password_hash,name,must_change_password) SELECT 'second@example.com',password_hash,'第二嘉宾',FALSE FROM users WHERE id=%s RETURNING id",(operator,))
            row = cursor.fetchone()
            assert row is not None
            second = int(row[0])
            cursor.execute('INSERT INTO conference_admins(conference_id,user_id) VALUES (%s,%s)',(cid,second))
            cursor.execute('INSERT INTO conference_guests(conference_id,user_id) VALUES (%s,%s),(%s,%s)',(cid,operator,cid,second))
            cursor.execute("INSERT INTO conference_topics(conference_id,name,is_published) VALUES (%s,'数据库专题',TRUE) RETURNING id",(cid,))
            row = cursor.fetchone()
            assert row is not None
            topic = int(row[0])
            talks = []
            for index,speaker in enumerate([operator,operator,second]):
                cursor.execute('INSERT INTO conference_talks(conference_id,topic_id,speaker_id,title,is_published) VALUES (%s,%s,%s,%s,TRUE) RETURNING id',
                               (cid,topic,speaker,f'报告{index+1}'))
                row = cursor.fetchone()
                assert row is not None
                talks.append(str(row[0]))
    timeline = app.state.conference_service.get_timeline(cid,operator)
    assert timeline.starts_at
    form = ScheduleForm(event_type='activity',name='开幕式',starts_at=timeline.starts_at,ends_at=timeline.starts_at+timedelta(hours=1),location='报告厅A',is_published=True)
    return cid,second,talks,form


def test_schedule_intervals_and_location(environment: TestEnvironment) -> None:
    app,_,_,operator = environment
    cid,_,_,form = ready(environment)
    service = app.state.schedule_service
    first = service.save(cid,operator,form)
    for start,end in [(15,45),(30,90),(0,120)]:
        with pytest.raises(BusinessError) as error:
            service.save(cid,operator,form.model_copy(update={'starts_at':form.starts_at+timedelta(minutes=start),'ends_at':form.starts_at+timedelta(minutes=end)}))
        assert error.value.code == 'SCHEDULE_TIME_CONFLICT'
    adjacent = service.save(cid,operator,form.model_copy(update={'name':'茶歇','starts_at':form.ends_at,'ends_at':form.ends_at+timedelta(minutes=15)}))
    assert adjacent.id != first.id
    assert service.save(cid,operator,form.model_copy(update={'location':'报告厅B'})).id != first.id
    assert service.save(cid,operator,form,int(first.id),first.etag).id == first.id
    with pytest.raises(BusinessError): service.save(cid,operator,form.model_copy(update={'starts_at':form.starts_at-timedelta(seconds=1)}))


def test_schedule_speaker_duplicate_and_publication(environment: TestEnvironment) -> None:
    app,_,database,operator = environment
    cid,_,talks,form = ready(environment)
    service = app.state.schedule_service
    talk_form = form.model_copy(update={'event_type':'talk','talk_id':talks[0],'name':None})
    first = service.save(cid,operator,talk_form)
    with pytest.raises(BusinessError) as conflict:
        service.save(cid,operator,talk_form.model_copy(update={'talk_id':talks[1],'location':'报告厅B'}))
    assert conflict.value.code == 'SCHEDULE_TIME_CONFLICT'
    service.save(cid,operator,talk_form.model_copy(update={'talk_id':talks[2],'location':'报告厅B'}))
    with pytest.raises(BusinessError) as duplicate:
        service.save(cid,operator,talk_form.model_copy(update={'starts_at':form.ends_at,'ends_at':form.ends_at+timedelta(hours=1)}))
    assert duplicate.value.code == 'TALK_ALREADY_SCHEDULED'
    with pytest.raises(BusinessError): service.save(cid,operator,talk_form.model_copy(update={'talk_id':'999999'}))
    assert len(service.public(cid)) == 2
    assert 'speaker_id' not in service.public(cid)[0].model_dump()
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE conference_topics SET is_published=FALSE WHERE conference_id=%s',(cid,))
    assert service.public(cid) == []
    state = service.read(cid,operator,int(first.id))
    with pytest.raises(BusinessError): service.save(cid,operator,talk_form,int(first.id),state.etag)
    unpublished = service.save(cid,operator,talk_form.model_copy(update={'is_published':False}),int(first.id),state.etag)
    assert not unpublished.publicly_visible


def test_schedule_two_admins_concurrent(environment: TestEnvironment) -> None:
    app,_,_,operator = environment
    cid,second,_,form = ready(environment)
    service = app.state.schedule_service
    def save(user_id: int) -> str:
        try:
            service.save(cid,user_id,form)
            return 'saved'
        except BusinessError as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save,[operator,second])) == ['SCHEDULE_TIME_CONFLICT','saved']
    assert len(service.list_managed(cid,operator).items) == 1


def test_schedule_routes_versions_visibility(environment: TestEnvironment) -> None:
    app,client,database,operator = environment
    cid,_,_,form = ready(environment)
    base = f'/api/manage/conferences/{cid}/schedule-events'
    public = f'/api/conferences/{cid}/schedule-events'
    headers = {**ORIGIN,'X-CSRF-Token':client.get('/api/auth/session').json()['csrf_token']}
    data = form.model_dump(mode='json')
    assert client.post(base,headers=ORIGIN,json=data).status_code == 403
    assert client.post(base,headers=headers,json={**data,'ends_at':data['starts_at']}).status_code == 422
    assert client.post(base,headers=headers,json={**data,'starts_at':'2026-12-01T08:00:00'}).status_code == 422
    created = client.post(base,headers=headers,json=data)
    assert created.status_code == 201
    event = created.json()
    url = base+'/'+event['id']
    assert client.get(public).json()[0]['title'] == '开幕式'
    headers['If-Match'] = created.headers['etag']
    changed = client.put(url,headers=headers,json={**data,'name':'欢迎会'})
    assert changed.status_code == 200
    assert client.put(url,headers=headers,json=data).status_code == 409
    assert client.request('DELETE',url,headers=headers,json={}).status_code == 409
    assert client.get(f'/api/manage/conferences/{cid+100}/schedule-events/{event["id"]}').status_code == 404
    headers['If-Match'] = changed.headers['etag']
    assert client.request('DELETE',url,headers=headers,json={}).status_code == 204
    assert client.get(public).json() == []
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE conferences SET is_published=FALSE WHERE id=%s',(cid,))
            cursor.execute('DELETE FROM conference_admins WHERE conference_id=%s AND user_id=%s',(cid,operator))
    assert client.get(public).status_code == 404
    assert client.get(base).status_code == 404


def test_schedule_unpublished_occupies_time_and_range_change(environment: TestEnvironment) -> None:
    app,_,database,operator = environment
    cid,_,_,form = ready(environment)
    service = app.state.schedule_service
    service.save(cid,operator,form.model_copy(update={'is_published':False}))
    assert service.public(cid) == []
    with pytest.raises(BusinessError): service.save(cid,operator,form)
    # 尚未发布的会议也不能把已有日程移出举办范围。
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE conferences SET is_published=FALSE,published_at=NULL WHERE id=%s',(cid,))
    current = app.state.conference_service.get_timeline(cid,operator)
    data = ConferenceTimelineUpdate.model_validate({key:getattr(current,key) for key in ConferenceTimelineUpdate.model_fields})
    data.starts_at = form.ends_at
    with pytest.raises(BusinessError) as error:
        app.state.conference_service.update_timeline(cid,operator,data,f'"{current.updated_at.isoformat()}"')
    assert error.value.code == 'SCHEDULE_OUT_OF_RANGE'
