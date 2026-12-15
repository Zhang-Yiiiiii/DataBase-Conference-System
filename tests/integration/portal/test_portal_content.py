from datetime import datetime, timedelta, timezone

from tests.helpers.auth import ORIGIN, TestEnvironment
from tests.helpers.paper_files import pdf
from tests.helpers.schedule import ready


def test_announcements_period_and_file_access(environment: TestEnvironment) -> None:
    _, client, _, _ = environment
    cid, _, _, _ = ready(environment)
    base = f'/api/manage/conferences/{cid}'
    public = f'/api/conferences/{cid}/announcements'
    headers = {**ORIGIN,'X-CSRF-Token':client.get('/api/auth/session').json()['csrf_token']}
    file = client.post(base+'/files/portal/announcement',headers=headers,files={'file':('notice.pdf',pdf())})
    assert file.status_code == 201, file.text
    now = datetime.now(timezone.utc)
    form = dict(title='通知',content='会议提醒',publisher_name='主办方',is_published=True,is_urgent=True,
                valid_from=(now+timedelta(days=1)).isoformat(),valid_until=(now+timedelta(days=2)).isoformat(),pdf_file_id=file.json()['id'])
    saved = client.post(base+'/announcements',headers=headers,json=form)
    assert saved.status_code == 201, saved.text
    url = base+'/announcements/'+saved.json()['id']
    cookie = dict(client.cookies)
    client.cookies.clear()
    assert client.get(public).json() == []
    assert client.get('/api/files/'+file.json()['id']+'/content').status_code == 403
    client.cookies.update(cookie)
    form['valid_from'] = (now-timedelta(days=2)).isoformat()
    form['valid_until'] = (now-timedelta(days=1)).isoformat()
    changed = client.put(url,headers={**headers,'If-Match':saved.headers['etag']},json=form)
    assert changed.status_code == 200, changed.text
    assert client.put(url,headers={**headers,'If-Match':saved.headers['etag']},json=form).status_code == 409
    client.cookies.clear()
    assert client.get(public).json() == []
    assert len(client.get(public+'?scope=history').json()) == 1
    assert client.get(public+'/'+saved.json()['id']).status_code == 200
    assert client.get('/api/files/'+file.json()['id']+'/content').status_code == 200
    client.cookies.update(cookie)
    assert client.request('DELETE',url,headers={**headers,'If-Match':changed.headers['etag']},json={}).status_code == 204
    client.cookies.clear()
    assert client.get('/api/files/'+file.json()['id']+'/content').status_code == 403


def test_resources_and_members(environment: TestEnvironment) -> None:
    _, client, _, operator = environment
    cid, _, _, _ = ready(environment)
    base = f'/api/manage/conferences/{cid}'
    headers = {**ORIGIN,'X-CSRF-Token':client.get('/api/auth/session').json()['csrf_token']}
    assert client.post(base+'/resources',headers=headers,json={'title':'资料','is_published':True}).status_code == 422
    file = client.post(base+'/files/portal/resource',headers=headers,files={'file':('guide.pdf',pdf())}).json()
    resource = client.post(base+'/resources',headers=headers,json={'title':'指南','file_id':file['id'],'is_published':True})
    assert resource.status_code == 201,resource.text
    member = client.post(base+'/members',headers=headers,json={'name':'主席','user_id':str(operator),'positions':['主席','委员']})
    assert member.status_code == 201, member.text
    assert client.post(base+'/members',headers=headers,json={'name':'重复','user_id':str(operator),'positions':['委员']}).status_code == 409
    assert client.post(base+'/members',headers=headers,json={'name':'错误','positions':[]}).status_code == 422
    assert client.post(base+'/members',headers=headers,json={'name':'错误','positions':['委员'],'homepage_url':'javascript:alert(1)'}).status_code == 422
    client.cookies.clear()
    rows = client.get(f'/api/conferences/{cid}/members').json()
    assert len(rows) == 1 and len(rows[0]['positions']) == 2 and 'user_id' not in rows[0]
    assert client.get(f'/api/conferences/{cid}/resources').json()[0]['file_id'] == file['id']
    assert client.get('/api/files/'+file['id']+'/content').status_code == 200
    assert client.get(base+'/members').status_code == 401
