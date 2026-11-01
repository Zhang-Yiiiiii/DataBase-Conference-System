from test_auth import environment, TestEnvironment, ORIGIN
from test_schedule import ready


def test_platform_admins_and_deletion(environment: TestEnvironment) -> None:
    app, client, database, operator = environment
    cid, second, _, _ = ready(environment)
    headers = {**ORIGIN,'X-CSRF-Token':client.get('/api/auth/session').json()['csrf_token']}
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE users SET is_platform_admin=TRUE WHERE id=%s',(operator,))
    page = client.get('/api/platform/conferences').json()
    current = next(item for item in page['items'] if item['id'] == str(cid))
    url = f'/api/platform/conferences/{cid}/admins'
    assert client.put(url,headers={**headers,'If-Match':current['etag']},json={'user_ids':[]}).status_code == 422
    assert client.put(url,headers={**headers,'If-Match':current['etag']},json={'user_ids':['9999999']}).status_code == 422
    saved = client.put(url,headers={**headers,'If-Match':current['etag']},json={'user_ids':[str(second)]})
    assert saved.status_code == 200, saved.text
    assert client.get(f'/api/manage/conferences/{cid}/talks').status_code == 404
    assert client.put(url,headers={**headers,'If-Match':current['etag']},json={'user_ids':[str(operator)]}).status_code == 409
    assert client.request('DELETE',f'/api/platform/conferences/{cid}',headers={**headers,'If-Match':saved.json()['etag']},json={}).status_code == 409
    created = client.post('/api/platform/conferences',headers=headers,json={'name':'空会议','admin_user_ids':[operator]})
    assert created.status_code == 201,created.text
    empty = client.get('/api/platform/conferences?q=空会议').json()['items'][0]
    assert client.request('DELETE','/api/platform/conferences/'+empty['id'],headers={**headers,'If-Match':empty['etag']},json={}).status_code == 204
    assert client.get('/api/platform/conferences?q=空会议').json()['total'] == 0


def test_admin_edits_reviewer_profile(environment: TestEnvironment) -> None:
    app, client, _, operator = environment
    cid, second, _, _ = ready(environment)
    from app.modules.reviewers.schemas import ReviewerProfileUpdate
    app.state.program_service.join_reviewer(cid,second,ReviewerProfileUpdate(review_capacity=3,keywords=[]))
    headers = {**ORIGIN,'X-CSRF-Token':client.get('/api/auth/session').json()['csrf_token']}
    url = f'/api/manage/conferences/{cid}/reviewers/{second}'
    result = client.get(url)
    data = {'review_capacity':5,'keywords':[{'keyword_zh':'数据库','keyword_en':'Database'}]}
    saved = client.put(url,headers={**headers,'If-Match':result.headers['etag']},json=data)
    assert saved.status_code == 200 and saved.json()['review_capacity'] == 5
    assert client.put(url,headers={**headers,'If-Match':result.headers['etag']},json=data).status_code == 409
    client.cookies.clear()
    assert client.get('/api/platform/conferences').status_code == 401
