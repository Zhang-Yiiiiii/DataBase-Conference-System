import csv
import json
from datetime import datetime
from io import StringIO

import pytest
from psycopg2.extensions import connection as DatabaseConnection

from app.core.errors import BusinessError
from app.modules.reviewers.import_service import ExpertImportService, COLUMNS
from app.modules.reviewers.schemas import ExpertImportRow
from test_auth import TestEnvironment, environment, ORIGIN
from test_conference_timeline import prepare
from test_reviewers import form


def csv_bytes(rows: list[dict[str, str]]) -> bytes:
    """标准CSV编码，覆盖关键词JSON引号及简介换行。"""
    output = StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode('utf-8-sig')


def row(email: str = 'new-expert@example.com') -> dict[str, str]:
    return {'email': email, 'name': '专家', 'review_capacity': '3', 'biography': '第一行\n第二行',
            'keywords_json': json.dumps([{'keyword_zh': '数据库', 'keyword_en': 'Database'}], ensure_ascii=False)}


def test_preview_confirm_and_repeat(environment: TestEnvironment) -> None:
    """预览不写数据；确认新建、复用、跳过，保留已有账号及已有身份资料。"""
    app, client, database, user_id = environment
    conference_id, headers = prepare(environment)
    app.state.reviewer_service.add(conference_id, user_id, form('already@example.com'))
    base = f'/api/manage/conferences/{conference_id}/experts'
    template = client.get(base + '/import-template')
    assert template.status_code == 200 and template.content.startswith(b'\xef\xbb\xbf')
    records = [row(), row('learner@example.com'), row('already@example.com'), row('not-email')]
    preview = client.post(base + '/import-preview', headers=headers, files={'file': ('experts.csv', csv_bytes(records))})
    assert preview.status_code == 200, preview.text
    assert [item['action'] for item in preview.json()['rows']] == ['created', 'linked', 'skipped', 'failed']
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM users')
            assert cursor.fetchone() == (2,)
            cursor.execute('SELECT COUNT(*) FROM email_tasks')
            assert cursor.fetchone() == (1,)
    # 确认时直接传回所有原始行，服务端仍逐行校验，不信任预览结果。
    payload = {'kind': 'reviewer', 'rows': [{'row_number': item['row_number'], 'values': item['values']} for item in preview.json()['rows']]}
    saved = client.post(base + '/import', headers=headers, json=payload)
    assert saved.status_code == 200, saved.text
    assert (saved.json()['created'], saved.json()['linked'], saved.json()['skipped'], saved.json()['failed']) == (1, 1, 1, 1)
    repeated = client.post(base + '/import', headers=headers, json=payload).json()
    assert repeated['created'] == repeated['linked'] == 0 and repeated['skipped'] == 3
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT id,biography,institution FROM users WHERE email='new-expert@example.com'")
            new_user = cursor.fetchone()
            assert new_user is not None and new_user[1:] == ('第一行\n第二行', None)
            cursor.execute('SELECT COUNT(*) FROM email_tasks')
            assert cursor.fetchone() == (2,)
            cursor.execute('SELECT name FROM users WHERE id=%s', (user_id,))
            assert cursor.fetchone() == ('学习账号',)
    profile = app.state.reviewer_service.profile(conference_id, new_user[0])
    assert profile.review_capacity == 3 and profile.keywords[0].keyword_en == 'Database'


def test_duplicates_and_confirmation_revalidation(environment: TestEnvironment) -> None:
    """重复邮箱各行报错，确认时重新检查已变化的数据库状态。"""
    app, _, database, user_id = environment
    conference_id, _ = prepare(environment)
    service = app.state.expert_import_service
    duplicate = service.parse(csv_bytes([row('Same@example.com'), row(' same@example.com ')]))
    assert service.process(conference_id, user_id, duplicate).failed == 2
    assert service.process(conference_id, user_id, duplicate, confirm=True).failed == 2
    rows = service.parse(csv_bytes([row()]))
    assert service.process(conference_id, user_id, rows).created == 1
    app.state.reviewer_service.add(conference_id, user_id, form('new-expert@example.com'))
    assert service.process(conference_id, user_id, rows, confirm=True).skipped == 1
    existing = app.state.auth_service.repository
    with database.transaction() as connection:
        account = existing.find_by_email(connection, 'new-expert@example.com')
        assert account is not None
    assert app.state.reviewer_service.profile(conference_id, account['id']).review_capacity == 0


def test_partial_failure_is_per_row(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    """第二行入队失败只回滚第二行，第一行的账号、身份和关键词保留。"""
    app, _, database, user_id = environment
    conference_id, _ = prepare(environment)
    original = app.state.auth_service.notifications.enqueue_initial_password

    def enqueue(connection: DatabaseConnection, user_id: int, email: str, password: str, created_at: datetime, expires_at: datetime) -> None:
        if email == 'fail@example.com':
            raise BusinessError('TEST_FAILURE', '模拟邮件入队失败', 503)
        original(connection, user_id, email, password, created_at, expires_at)

    monkeypatch.setattr(app.state.auth_service.notifications, 'enqueue_initial_password', enqueue)
    rows = app.state.expert_import_service.parse(csv_bytes([row(), row('fail@example.com')]))
    result = app.state.expert_import_service.process(conference_id, user_id, rows, confirm=True)
    assert result.created == 1 and result.failed == 1
    assert result.rows[1].errors == ['模拟邮件入队失败']
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM users WHERE email='fail@example.com'")
            assert cursor.fetchone() == (0,)
            cursor.execute('SELECT COUNT(*) FROM reviewer_keywords')
            assert cursor.fetchone() == (1,)


def test_route_guards(environment: TestEnvironment) -> None:
    app, client, _, user_id = environment
    conference_id, headers = prepare(environment)
    base = f'/api/manage/conferences/{conference_id}/experts'
    assert client.post(base + '/import-preview', headers=ORIGIN, files={'file': ('experts.csv', csv_bytes([row()]))}).status_code == 403
    assert client.post(base + '/import-preview', headers=headers, files={'file': ('experts.xlsx', b'not-csv')}).status_code == 422
    assert client.post(base + '/import', headers=headers, json={'kind': 'guest', 'rows': []}).status_code == 422
    with pytest.raises(BusinessError) as denied:
        app.state.expert_import_service.process(conference_id, user_id+100, [ExpertImportRow(row_number=2, values=row())])
    assert denied.value.status_code == 403


@pytest.mark.parametrize('content', [b'', b'\xff\xfe', b'email,name,name\na,b,c', b'unknown,name\na,b',
                                    b'email,name\na,b,c', b'x' * (2 * 1024 * 1024 + 1),
                                    b'email,name\n' + b'a@example.com,A\n' * 501],
                         ids=['empty','encoding','duplicate-columns','missing-email','extra-cell','large-file','too-many-rows'])
def test_csv_boundaries(content: bytes) -> None:
    with pytest.raises(BusinessError):
        ExpertImportService.parse(content)


def test_500_rows_allowed() -> None:
    assert len(ExpertImportService.parse(b'email,name\n' + b'a@example.com,A\n' * 500)) == 500
