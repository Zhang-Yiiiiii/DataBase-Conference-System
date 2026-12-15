from app.modules.conferences.schemas import ConferenceCreate
from tests.helpers.auth import TestEnvironment
from tests.helpers.paper_registration import ready


def test_managed_inventory_search_and_permissions(environment: TestEnvironment) -> None:
    """总表包含未送审和撤稿，分页与筛选一致，会议身份和论文归属均须满足。"""
    app, client, database, uid = environment
    cid, data = ready(environment)
    first = app.state.paper_service.register(cid, uid, data)
    second = app.state.paper_service.register(cid, uid, data)
    other = app.state.conference_service.create_conference(ConferenceCreate(name='另一会议', admin_user_ids=[uid]))
    base = f'/api/manage/conferences/{cid}/papers'
    page = client.get(base, params={'page_size': 1})
    assert page.status_code == 200, page.text
    assert page.json()['total'] == 2 and page.json()['items'][0]['id'] == second.id
    assert page.json()['items'][0]['status'] == 'registered'
    assert client.get(base, params={'page_size': 1, 'page': 2}).json()['items'][0]['id'] == first.id
    assert client.get(base, params={'keyword': first.paper_number}).json()['total'] == 1
    assert client.get(base, params={'keyword': "%' OR 1=1 --"}).json()['total'] == 0
    detail = client.get(base + '/' + first.id)
    assert detail.status_code == 200 and not detail.json()['can_edit']
    assert detail.json()['authors'][0]['email'] == 'learner@example.com'
    assert client.get(f'/api/manage/conferences/{other}/papers/{first.id}').status_code == 404
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET withdrawn_at=clock_timestamp(),withdrawal_reason='撤稿' WHERE id=%s", (second.id,))
    filtered = client.get(base, params={'status': 'withdrawn'}).json()
    assert filtered['total'] == 1 and filtered['items'][0]['id'] == second.id
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE papers SET deleted_at=clock_timestamp() WHERE id=%s', (first.id,))
    assert client.get(base).json()['total'] == 1
    assert client.get(base + '/' + first.id).status_code == 404
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM conference_admins WHERE conference_id=%s', (cid,))
            cursor.execute('UPDATE users SET is_platform_admin=TRUE WHERE id=%s', (uid,))
    assert client.get(base).status_code == 404
    assert client.get(base + '/' + second.id).status_code == 404


def test_managed_decision_status(environment: TestEnvironment) -> None:
    """管理员能区分未发布决定与正式结果，退出优先显示，原决定仍保留。"""
    app, client, database, uid = environment
    cid, data = ready(environment)
    paper = app.state.paper_service.register(cid, uid, data)
    base = f'/api/manage/conferences/{cid}/papers'
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO paper_decisions(paper_id,decision,reason,confirmed_by) VALUES (%s,'accept','通过',%s)", (paper.id, uid))
    assert client.get(base).json()['items'][0]['status'] == 'decision_pending'
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE paper_decisions SET published_at=clock_timestamp() WHERE paper_id=%s', (paper.id,))
    assert client.get(base, params={'status': 'accepted'}).json()['total'] == 1
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET exited_at=clock_timestamp(),exit_reason='退出',exited_by=%s WHERE id=%s", (uid, paper.id))
    assert client.get(base).json()['items'][0]['status'] == 'exited'
