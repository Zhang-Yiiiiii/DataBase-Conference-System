from io import BytesIO

from tests.helpers.auth import ORIGIN, TestEnvironment
from tests.helpers.paper_files import pdf
from tests.helpers.paper_registration import ready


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
