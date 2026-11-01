from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from zipfile import ZipFile
import pytest
from app.core.errors import BusinessError
from app.modules.program.schemas import TopicForm, TalkForm
from app.modules.reviewers.schemas import ReviewerImportData, ReviewerProfileUpdate
from test_auth import environment, TestEnvironment, ORIGIN
from test_schedule import ready
from test_paper_files import pdf


@pytest.mark.parametrize('file_type', ['pdf', 'pptx'])
def test_program_crud_visibility_and_files(environment: TestEnvironment, file_type: str) -> None:
    app, client, _, operator = environment
    cid, _, _, _ = ready(environment)
    service = app.state.program_service
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token']}
    base = f'/api/manage/conferences/{cid}'
    topic = client.post(base+'/topics', headers=headers, json={'name':'新专题','is_published':True}).json()
    content = pdf()
    if file_type == 'pptx':
        stream = BytesIO()
        with ZipFile(stream, 'w') as archive:
            archive.writestr('[Content_Types].xml', '<Types/>')
            archive.writestr('ppt/presentation.xml', '<presentation/>')
        content = stream.getvalue()
    uploaded = client.post(base+'/files/slides', headers=headers, files={'file':('slides.'+file_type, content)})
    assert uploaded.status_code == 201, uploaded.text
    file_id = uploaded.json()['id']
    data = {'topic_id':topic['id'],'speaker_id':str(operator),'title':'新报告','slides_file_id':file_id,'slides_public':True,'is_published':True}
    saved = client.post(base+'/talks',headers=headers,json=data)
    assert saved.status_code == 201, saved.text
    talk = saved.json()
    assert client.post(base+'/talks',headers=headers,json=data).status_code == 409
    topic = client.get(base+'/topics/'+topic['id']).json()
    assert topic['actual_talk_count'] == 1 and topic['planned_talk_count'] == 0
    assert client.request('DELETE',base+'/topics/'+topic['id'],headers={**headers,'If-Match':topic['etag']},json={}).status_code == 409
    assert client.request('DELETE',base+'/guests/'+str(operator),headers=headers,json={}).status_code == 409
    assert client.put(base+'/talks/'+talk['id'],headers={**headers,'If-Match':'stale'},json=data).status_code == 409
    public = service.public(cid)[1][-1]
    assert public.slides_file_id == file_id and 'email' not in public.model_dump()
    client.cookies.clear()
    download = client.get('/api/files/'+file_id+'/content')
    assert download.status_code == 200
    assert download.content == content
    if file_type == 'pptx':
        assert download.headers['content-type'] == 'application/vnd.openxmlformats-officedocument.presentationml.presentation'
        assert download.headers['content-disposition'].startswith('attachment;')
    service.save_topic(cid,operator,TopicForm(name='新专题',is_published=False),int(topic['id']),topic['etag'])
    assert all(item.id != talk['id'] for item in service.public(cid)[1])
    assert client.get('/api/files/'+file_id+'/content').status_code in (401,403,404)
    current = next(item for item in service.talks(cid,operator) if item.id == talk['id'])
    service.delete_talk(cid,operator,int(current.id),current.etag)
    with service.database.transaction() as connection:
        record = app.state.file_service.repository.find(connection,int(file_id))
        assert record is not None and record.cleanup_after is not None


def test_program_schedule_change_and_guards(environment: TestEnvironment) -> None:
    app, _, _, operator = environment
    cid, second, talks, form = ready(environment)
    program, schedule = app.state.program_service, app.state.schedule_service
    schedule.save(cid,operator,form.model_copy(update={'event_type':'talk','talk_id':talks[0],'name':None}))
    schedule.save(cid,operator,form.model_copy(update={'event_type':'talk','talk_id':talks[2],'name':None,'location':'B厅'}))
    current = program.talks(cid,operator)[0]
    data = TalkForm.model_validate({key:getattr(current,key) for key in TalkForm.model_fields})
    with pytest.raises(BusinessError) as conflict:
        program.save_talk(cid,operator,data.model_copy(update={'speaker_id':str(second)}),int(current.id),current.etag)
    assert conflict.value.code == 'SCHEDULE_TIME_CONFLICT'
    changed = program.save_talk(cid,operator,data.model_copy(update={'title':'修改后的报告'}),int(current.id),current.etag)
    assert schedule.public(cid)[0].title == '修改后的报告'
    with pytest.raises(BusinessError): program.delete_talk(cid,operator,int(changed.id),changed.etag)
    with pytest.raises(BusinessError): program.save_talk(cid,operator,data.model_copy(update={'topic_id':'999999'}))
    with pytest.raises(BusinessError): program.save_talk(cid,operator,data.model_copy(update={'speaker_id':'999999'}))


def test_program_concurrent_schedule_and_speaker(environment: TestEnvironment) -> None:
    app, _, _, operator = environment
    cid, second, talks, form = ready(environment)
    program, schedule = app.state.program_service, app.state.schedule_service
    schedule.save(cid,operator,form.model_copy(update={'event_type':'talk','talk_id':talks[0],'name':None}))
    current = program.talks(cid,operator)[0]
    data = TalkForm.model_validate({key:getattr(current,key) for key in TalkForm.model_fields}).model_copy(update={'speaker_id':str(second)})
    def change(action: str) -> str:
        try:
            if action == 'talk': program.save_talk(cid,operator,data,int(current.id),current.etag)
            else: schedule.save(cid,second,form.model_copy(update={'event_type':'talk','talk_id':talks[2],'name':None,'location':'另一会场'}))
            return 'saved'
        except BusinessError as error: return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(change,['talk','schedule'])) == ['SCHEDULE_TIME_CONFLICT','saved']


def test_guest_account_and_self_reviewer(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    app, _, database, operator = environment
    cid, _, _, _ = ready(environment)
    service = app.state.program_service
    form = ReviewerImportData(email='guest-new@example.com',name='新嘉宾',institution='学校',department='学院')
    created = service.add_guest(cid,operator,form)
    assert created.account_created and created.membership_created
    uid = int(created.guest.user_id)
    duplicate = service.add_guest(cid,operator,form.model_copy(update={'name':'不能覆盖'}))
    assert not duplicate.account_created and not duplicate.membership_created and duplicate.guest.name == '新嘉宾'
    assert not service.own_guests(uid)[0].is_reviewer
    profile = service.join_reviewer(cid,uid,ReviewerProfileUpdate(review_capacity=3,keywords=[]))
    assert service.own_guests(uid)[0].is_reviewer
    assert profile.review_capacity == 3
    assert service.join_reviewer(cid,uid,ReviewerProfileUpdate(review_capacity=9,keywords=[])).review_capacity == 3
    service.delete_guest(cid,operator,uid)
    with database.transaction() as connection:
        assert app.state.auth_service.repository.find_by_email(connection,'guest-new@example.com') is not None
    with pytest.raises(BusinessError): service.join_reviewer(cid,uid,ReviewerProfileUpdate(review_capacity=3,keywords=[]))
    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError('模拟邮件入队失败')
    monkeypatch.setattr(service.auth.notifications,'enqueue_initial_password',fail)
    with pytest.raises(RuntimeError): service.add_guest(cid,operator,form.model_copy(update={'email':'rollback@example.com'}))
    with database.transaction() as connection:
        assert app.state.auth_service.repository.find_by_email(connection,'rollback@example.com') is None


def test_slides_format_permissions(environment: TestEnvironment) -> None:
    app, client, _, operator = environment
    cid, _, _, _ = ready(environment)
    base = f'/api/manage/conferences/{cid}/files/slides'
    headers = {**ORIGIN, 'X-CSRF-Token':client.get('/api/auth/session').json()['csrf_token']}
    assert client.post(base,headers=ORIGIN,files={'file':('a.pdf',pdf())}).status_code == 403
    for name, content in [('a.txt',b'text'),('a.ppt',b'not ppt'),('a.pptx',b'not zip'),('a.pdf',b'x'*(10*1024*1024+1))]:
        assert client.post(base,headers=headers,files={'file':(name,content)}).status_code == 422
    stream = BytesIO()
    with ZipFile(stream,'w') as archive:
        archive.writestr('[Content_Types].xml','<Types/>')
        archive.writestr('ppt/presentation.xml','<presentation/>')
    result = client.post(base,headers=headers,files={'file':('a.pptx',stream.getvalue())})
    assert result.status_code == 201, result.text
    assert result.json()['file_type'] == 'pptx'
    client.cookies.clear()
    assert client.get(f'/api/manage/conferences/{cid}/topics').status_code == 401


def test_guest_csv_import(environment: TestEnvironment) -> None:
    _, client, _, _ = environment
    cid, _, _, _ = ready(environment)
    headers = {**ORIGIN, 'X-CSRF-Token':client.get('/api/auth/session').json()['csrf_token']}
    base = f'/api/manage/conferences/{cid}/experts'
    data = b'name,email,institution,department\nGuest,csv-guest@example.com,University,Department\n'
    response = client.post(base+'/import-preview',headers=headers,data={'kind':'guest'},files={'file':('guests.csv',data,'text/csv')})
    assert response.status_code == 200, response.text
    rows = response.json()['rows']
    confirmed = client.post(base+'/import',headers=headers,json={'kind':'guest','rows':[{'row_number':row['row_number'],'values':row['values']} for row in rows]})
    assert confirmed.status_code == 200, confirmed.text
    assert client.get(f'/api/manage/conferences/{cid}/guests?q=csv-guest').json()['total'] == 1
