from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import BytesIO
from threading import Event, Thread
from time import monotonic

import pytest
from psycopg2.extensions import connection as DatabaseConnection

from app.modules.conferences.schemas import ConferenceTimelineUpdate
from app.modules.papers.scheduler import poll_deadlines
from app.core.errors import BusinessError
from test_auth import TestEnvironment, environment, ORIGIN
from test_paper_files import pdf
from test_paper_registration import ready


def registered(environment: TestEnvironment, body: bool = True) -> tuple[int, str, dict[str, str]]:
    """准备本人论文，返回会议、论文编号和写请求头。"""
    app, client, _, user_id = environment
    conference_id, data = ready(environment)
    if body:
        data.body_file_id = app.state.paper_service.upload_file(conference_id, user_id, 'body', 'paper.pdf', BytesIO(pdf())).id
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token']}
    saved = client.post(f'/api/conferences/{conference_id}/papers', headers=headers, json=data.model_dump())
    assert saved.status_code == 201, saved.text
    return conference_id, saved.json()['id'], {**headers, 'If-Match': saved.headers['etag']}


def expire(environment: TestEnvironment, conference_id: int) -> None:
    """将正文截止放在两秒前，避免本地数据库时钟校准影响流程测试。"""
    with environment[2].transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE conferences SET abstract_due_at=clock_timestamp()-INTERVAL '1 hour',paper_due_at=clock_timestamp()-INTERVAL '2 seconds' WHERE id=%s", (conference_id,))


def test_delete_keeps_number_and_releases_files(environment: TestEnvironment) -> None:
    """删除从列表移除论文并释放文件，但保留编号且拒绝恢复和重复删除。"""
    app, client, database, _ = environment
    _, paper_id, headers = registered(environment)
    detail = client.get(f'/api/papers/{paper_id}').json()
    assert detail['can_delete'] and not detail['can_withdraw']
    assert client.request('DELETE', f'/api/papers/{paper_id}', headers=ORIGIN, json={}).status_code == 403
    assert client.request('DELETE', f'/api/papers/{paper_id}', headers={**headers, 'If-Match': '"old"'}, json={}).status_code == 409
    response = client.request('DELETE', f'/api/papers/{paper_id}', headers=headers, json={})
    assert response.status_code == 204, response.text
    assert client.get(f'/api/papers/{paper_id}').status_code == 404
    assert client.get('/api/me/papers').json()['total'] == 0
    assert client.request('DELETE', f'/api/papers/{paper_id}', headers=headers, json={}).status_code == 404
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT paper_number,deleted_at IS NOT NULL,body_file_id FROM papers WHERE id=%s', (paper_id,))
            assert cursor.fetchone() == (detail['paper_number'], True, None)
            cursor.execute('SELECT cleanup_after IS NOT NULL FROM files WHERE id=%s', (detail['body_file_id'],))
            assert cursor.fetchone() == (True,)
            cursor.execute("UPDATE files SET cleanup_after=clock_timestamp()-INTERVAL '1 second'")
    assert app.state.file_service.cleanup_unused() == 1


def test_withdraw_window_and_preservation(environment: TestEnvironment) -> None:
    """摘要前不能撤稿，摘要后不能删除；撤稿保留文件，重复请求拒绝。"""
    _, client, database, _ = environment
    conference_id, paper_id, headers = registered(environment)
    url = f'/api/papers/{paper_id}'
    assert client.post(url + '/withdrawal', headers=headers, json={'reason': '不再参会'}).status_code == 409
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE conferences SET abstract_due_at=clock_timestamp() WHERE id=%s', (conference_id,))
    assert client.request('DELETE', url, headers=headers, json={}).status_code == 409
    assert client.get(url).json()['can_withdraw']
    assert client.post(url + '/withdrawal', headers=headers, json={'reason': '  '}).status_code == 422
    response = client.post(url + '/withdrawal', headers=headers, json={'reason': ' 修改研究方向 '})
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail['withdrawal_reason'] == '修改研究方向'
    assert detail['eligibility'] == 'ineligible'
    assert not detail['can_edit'] and not detail['can_withdraw'] and not detail['can_delete']
    assert client.get(f"/api/files/{detail['body_file_id']}/content").status_code == 200
    assert client.post(url + '/withdrawal', headers={**headers, 'If-Match': response.headers['etag']}, json={'reason': '重复'}).status_code == 409
    assert client.get('/api/me/papers').json()['total'] == 1


@pytest.mark.parametrize('complete', [True, False])
def test_deadline_once_and_extension(environment: TestEnvironment, complete: bool) -> None:
    """截止前pending，截止后保存资格；延期重置后按新截止重查。"""
    app, client, database, user_id = environment
    conference_id, paper_id, _ = registered(environment, complete)
    lifecycle = app.state.paper_lifecycle_service
    assert lifecycle.check_due() == 0
    expire(environment, conference_id)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(lambda _: lifecycle.check_due(), range(2))) == 1
    detail = client.get(f'/api/papers/{paper_id}').json()
    assert detail['eligibility'] == ('eligible' if complete else 'ineligible')
    assert detail['eligibility_checked_at'] is not None
    assert lifecycle.check_due() == 0
    # 通过正式会议服务延期，验证与已有资格重置逻辑衔接。
    with database.transaction() as connection:
        current = app.state.conference_service.conference_repository.get_timeline(connection, conference_id)
    assert current is not None and current.paper_due_at is not None
    payload = ConferenceTimelineUpdate.model_validate(current.model_dump(include=set(ConferenceTimelineUpdate.model_fields)))
    payload.paper_due_at = current.paper_due_at + timedelta(days=1)
    app.state.conference_service.update_timeline(conference_id, user_id, payload, f'"{current.updated_at.isoformat()}"')
    assert client.get(f'/api/papers/{paper_id}').json()['eligibility'] == 'pending'
    assert lifecycle.check_due() == 0
    expire(environment, conference_id)
    assert lifecycle.check_due() == 1


def test_published_result_prevents_withdrawal(environment: TestEnvironment) -> None:
    """实际结果已发布时，不因计划发布时间尚未来到而允许撤稿。"""
    _, client, database, user_id = environment
    conference_id, paper_id, headers = registered(environment)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE conferences SET abstract_due_at=clock_timestamp() WHERE id=%s', (conference_id,))
            cursor.execute("INSERT INTO paper_decisions(paper_id,decision,reason,confirmed_by,published_at) VALUES (%s,'accept','测试',%s,clock_timestamp())", (paper_id, user_id))
    assert not client.get(f'/api/papers/{paper_id}').json()['can_withdraw']
    assert client.post(f'/api/papers/{paper_id}/withdrawal', headers=headers, json={'reason': '退出'}).status_code == 409


def test_rollback_and_owner(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    """删除后段失败时恢复文件关联和清理时间；非本人不允许操作。"""
    app, client, database, user_id = environment
    _, paper_id, headers = registered(environment)
    with pytest.raises(BusinessError) as error:
        app.state.paper_lifecycle_service.close(int(paper_id), user_id + 100, headers['If-Match'])
    assert error.value.status_code == 404
    original = app.state.paper_service.repository.close_paper

    def fail(connection: DatabaseConnection, paper_id: int, reason: str | None) -> None:
        original(connection, paper_id, reason)
        raise RuntimeError('模拟后段失败')

    monkeypatch.setattr(app.state.paper_service.repository, 'close_paper', fail)
    with pytest.raises(RuntimeError):
        app.state.paper_lifecycle_service.close(int(paper_id), user_id, headers['If-Match'])
    detail = client.get(f'/api/papers/{paper_id}').json()
    assert detail['body_file_id'] is not None and detail['can_delete']
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT cleanup_after FROM files WHERE id=%s', (detail['body_file_id'],))
            assert cursor.fetchone() == (None,)


def test_background_checks_without_page_visit(environment: TestEnvironment) -> None:
    """无需用户访问页面，周期检查能完成判定并响应停止信号。"""
    app, _, database, _ = environment
    conference_id, paper_id, _ = registered(environment)
    expire(environment, conference_id)
    stop = Event()
    thread = Thread(target=poll_deadlines, args=(app.state.paper_lifecycle_service, stop, 0.01))
    thread.start()
    try:
        deadline = monotonic() + 5
        while monotonic() < deadline:
            with database.transaction() as connection:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT eligibility FROM papers WHERE id=%s', (paper_id,))
                    if cursor.fetchone() == ('eligible',):
                        break
            stop.wait(0.03)
        else:
            pytest.fail('后台未完成截止判定')
    finally:
        stop.set()
        thread.join(timeout=5)
    assert not thread.is_alive()


@pytest.mark.parametrize('missing', ['keywords', 'physical_file'])
def test_incomplete_saved_materials(environment: TestEnvironment, missing: str) -> None:
    """截止检查既检查必填内容，也检查磁盘上的正文。"""
    app, client, database, _ = environment
    conference_id, paper_id, _ = registered(environment)
    detail = client.get(f'/api/papers/{paper_id}').json()
    with database.transaction() as connection:
        if missing == 'keywords':
            with connection.cursor() as cursor:
                cursor.execute('DELETE FROM paper_keywords WHERE paper_id=%s', (paper_id,))
        else:
            record = app.state.file_service.repository.find(connection, int(detail['body_file_id']))
            app.state.file_service.storage.remove(record.storage_key)
    expire(environment, conference_id)
    assert app.state.paper_lifecycle_service.check_due() == 1
    assert client.get(f'/api/papers/{paper_id}').json()['eligibility'] == 'ineligible'
