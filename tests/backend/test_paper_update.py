from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pytest
from psycopg2.extensions import connection as DatabaseConnection

from app.core.errors import BusinessError
from app.modules.papers.schemas import PaperCreate, PaperDetail, PaperUpdate, PaperKeywordInput
from app.modules.papers.service import PaperService
from test_auth import TestEnvironment, environment, ORIGIN
from test_paper_registration import ready
from test_paper_service import conference


def editable(environment: TestEnvironment) -> tuple[int, PaperDetail, dict[str, str]]:
    """登记两位作者、一位通讯作者，返回可修改的论文和版本。"""
    app, client, _, user_id = environment
    conference_id, model = ready(environment)
    data = model.model_dump()
    data['authors'].append({**data['authors'][0], 'email': 'other@example.com', 'author_order': 2, 'corresponding_order': 2})
    registered = app.state.paper_service.register(conference_id, user_id, PaperCreate.model_validate(data))
    loaded = client.get(f'/api/papers/{registered.id}')
    assert loaded.status_code == 200
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token'], 'If-Match': loaded.headers['etag']}
    return conference_id, PaperDetail.model_validate(loaded.json()), headers


def edit_data(detail: PaperDetail) -> PaperUpdate:
    """模拟前端保留持久ID、转换单位引用的完整编辑表单。"""
    return PaperUpdate.model_validate({
        'paper_type': detail.paper_type, 'title_zh': detail.title_zh, 'title_en': detail.title_en,
        'abstract_zh': detail.abstract_zh, 'abstract_en': detail.abstract_en,
        'keywords': [keyword.model_dump() for keyword in detail.keywords],
        'affiliations': [{**unit.model_dump(), 'client_key': f'u-{unit.id}'} for unit in detail.affiliations],
        'authors': [{**author.model_dump(exclude={'affiliation_ids'}), 'affiliation_keys': [f'u-{value}' for value in author.affiliation_ids]}
                    for author in detail.authors],
        'body_file_id': detail.body_file_id, 'attachment_file_ids': detail.attachment_file_ids,
    })


def test_swap_orders_emails_and_preserve_ids(environment: TestEnvironment) -> None:
    """摘要截止前可交换署名、通讯次序及邮箱，持久作者ID不变，旧版本拒绝。"""
    _, client, _, _ = environment
    _, detail, headers = editable(environment)
    data = edit_data(detail)
    first, second = data.authors
    first.author_order, second.author_order = second.author_order, first.author_order
    first.corresponding_order, second.corresponding_order = second.corresponding_order, first.corresponding_order
    first.email, second.email = second.email, first.email
    data.title_zh = '修改后的标题'
    url = f'/api/papers/{detail.id}'
    saved = client.put(url, headers=headers, json=data.model_dump())
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body['paper_number'] == detail.paper_number
    assert body['authors'][0]['id'] == second.id and body['authors'][1]['id'] == first.id
    assert body['authors'][0]['email'] == 'learner@example.com'
    assert saved.headers['etag'] != headers['If-Match']
    assert client.put(url, headers=headers, json=data.model_dump()).status_code == 409
    assert client.put(url, headers=ORIGIN, json=data.model_dump()).status_code == 403


def test_add_remove_before_abstract_deadline(environment: TestEnvironment) -> None:
    """截止前可增删作者和单位，保留本人，旧关联删除后重新关联。"""
    _, client, _, _ = environment
    _, detail, headers = editable(environment)
    data = edit_data(detail).model_dump()
    data['authors'].pop()
    data['authors'].append({**data['authors'][0], 'id': None, 'name': '新作者', 'email': 'new@example.com', 'author_order': 2, 'corresponding_order': None})
    data['affiliations'] = [{'id': None, 'client_key': 'new-unit', 'institution': '新大学', 'department': '新学院', 'postal_code': '123456'}]
    for author in data['authors']:
        author['affiliation_keys'] = ['new-unit']
    saved = client.put(f'/api/papers/{detail.id}', headers=headers, json=data)
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body['authors'][0]['id'] == detail.authors[0].id
    assert body['authors'][1]['id'] != detail.authors[1].id
    assert body['affiliations'][0]['id'] != detail.affiliations[0].id


def test_after_abstract_deadline_and_down_listing(environment: TestEnvironment) -> None:
    """下架不撤销已有编辑权；摘要截止后可改次序和单位，不能换身份或名单。"""
    _, client, database, _ = environment
    conference_id, detail, headers = editable(environment)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE conferences SET abstract_due_at=clock_timestamp()-INTERVAL '1 hour',is_published=FALSE WHERE id=%s", (conference_id,))
    latest = client.get(f'/api/papers/{detail.id}').json()
    assert latest['can_edit'] and latest['authors_locked']
    data = edit_data(detail)
    data.authors[0].author_order, data.authors[1].author_order = 2, 1
    data.authors[0].pinyin = 'Updated Pinyin'
    data.affiliations[0].institution = '修改单位'
    saved = client.put(f'/api/papers/{detail.id}', headers=headers, json=data.model_dump())
    assert saved.status_code == 200, saved.text
    headers['If-Match'] = saved.headers['etag']
    for change in ['name', 'email', 'id', 'add', 'remove']:
        invalid = edit_data(PaperDetail.model_validate(saved.json())).model_dump()
        if change == 'name':
            invalid['authors'][0]['name'] = '换人'
        elif change == 'email':
            invalid['authors'][0]['email'] = 'replacement@example.com'
        elif change == 'id':
            invalid['authors'][0]['id'] = None
        elif change == 'add':
            invalid['authors'].append({**invalid['authors'][0], 'id': None, 'email': 'new@example.com', 'author_order': 3, 'corresponding_order': None})
        else:
            invalid['authors'].pop(0)
        rejected = client.put(f'/api/papers/{detail.id}', headers=headers, json=invalid)
        assert rejected.status_code == 409 and rejected.json()['code'] == 'AUTHORS_LOCKED'


def test_reject_foreign_ids_and_closed_paper(environment: TestEnvironment) -> None:
    """拒绝越权、外来项目ID及正文截止后的写入。"""
    app, client, database, user_id = environment
    conference_id, detail, headers = editable(environment)
    data = edit_data(detail)
    data.authors[0].id = '999999'
    rejected = client.put(f'/api/papers/{detail.id}', headers=headers, json=data.model_dump())
    assert rejected.status_code == 422 and rejected.json()['code'] == 'PAPER_ITEM_NOT_FOUND'
    data = edit_data(detail)
    data.affiliations[0].id = '999999'
    assert client.put(f'/api/papers/{detail.id}', headers=headers, json=data.model_dump()).status_code == 422
    data = edit_data(detail)
    with pytest.raises(BusinessError) as caught:
        app.state.paper_service.update(int(detail.id), user_id + 999, data, headers['If-Match'])
    assert caught.value.status_code == 404
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE conferences SET abstract_due_at=clock_timestamp()-INTERVAL '2 hours',paper_due_at=clock_timestamp()-INTERVAL '1 hour' WHERE id=%s", (conference_id,))
    assert not client.get(f'/api/papers/{detail.id}').json()['can_edit']
    assert client.put(f'/api/papers/{detail.id}', headers=headers, json=data.model_dump()).status_code == 409


def test_update_rolls_back_temporary_values(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    """最后写入失败后，作者临时邮箱/次序、单位和版本均恢复。"""
    app, client, _, _ = environment
    _, detail, headers = editable(environment)
    data = edit_data(detail)
    data.authors[0].author_order, data.authors[1].author_order = 2, 1
    data.affiliations[0].institution = '不会保存的单位'

    def fail(connection: DatabaseConnection, paper_id: int, keywords: list[PaperKeywordInput]) -> None:
        raise RuntimeError('模拟最后一步失败')

    monkeypatch.setattr(app.state.paper_service.repository, 'create_keywords', fail)
    with pytest.raises(RuntimeError):
        client.put(f'/api/papers/{detail.id}', headers=headers, json=data.model_dump())
    loaded = client.get(f'/api/papers/{detail.id}')
    assert loaded.json() == detail.model_dump(mode='json')
    assert loaded.headers['etag'] == headers['If-Match']


def test_concurrent_updates_only_one_succeeds(environment: TestEnvironment) -> None:
    """两次携带相同版本的修改串行取得锁，后一次不能覆盖前一次。"""
    app, _, _, user_id = environment
    _, detail, headers = editable(environment)

    def save(title: str) -> str:
        data = edit_data(detail)
        data.title_zh = title
        try:
            app.state.paper_service.update(int(detail.id), user_id, data, headers['If-Match'])
            return 'saved'
        except BusinessError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(save, ['版本A', '版本B'])) == ['PAPER_CONFLICT', 'saved']


@pytest.mark.parametrize(('time', 'locked'), [('2026-11-02T07:59:59+08:00', False), ('2026-11-02T08:00:00+08:00', True)])
def test_exact_author_lock_boundary(environment: TestEnvironment, time: str, locked: bool) -> None:
    """恰好摘要截止时姓名邮箱锁定。"""
    _, detail, _ = editable(environment)
    data = edit_data(detail)
    data.authors[0].name = '新署名'
    if locked:
        with pytest.raises(BusinessError, match='摘要截止'):
            PaperService.validate_update(conference(), detail, data, datetime.fromisoformat(time))
    else:
        PaperService.validate_update(conference(), detail, data, datetime.fromisoformat(time))


def test_body_boundary_and_reopened_abstract(environment: TestEnvironment) -> None:
    """正文截止瞬间锁定；摘要延期重新开放后允许修改作者身份。"""
    _, client, database, _ = environment
    conference_id, detail, headers = editable(environment)
    data = edit_data(detail)
    PaperService.validate_update(conference(), detail, data, datetime.fromisoformat('2026-11-03T07:59:59.999999+08:00'))
    with pytest.raises(BusinessError) as caught:
        PaperService.validate_update(conference(), detail, data, datetime.fromisoformat('2026-11-03T08:00:00+08:00'))
    assert caught.value.code == 'PAPER_LOCKED'
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE conferences SET abstract_due_at=clock_timestamp()-INTERVAL '1 hour' WHERE id=%s", (conference_id,))
    assert client.get(f'/api/papers/{detail.id}').json()['authors_locked']
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE conferences SET abstract_due_at=clock_timestamp()+INTERVAL '1 hour' WHERE id=%s", (conference_id,))
    assert not client.get(f'/api/papers/{detail.id}').json()['authors_locked']
    data.authors[0].name = '新的署名'
    assert client.put(f'/api/papers/{detail.id}', headers=headers, json=data.model_dump()).status_code == 200


@pytest.mark.parametrize('state', ['withdrawn', 'exited', 'assigned'])
def test_inactive_papers_cannot_edit(environment: TestEnvironment, state: str) -> None:
    """撤稿、录用后退出或已发布评审分配时，页面提示和写入检查均锁定原稿。"""
    _, client, database, user_id = environment
    conference_id, detail, headers = editable(environment)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            if state == 'withdrawn':
                cursor.execute("UPDATE papers SET withdrawn_at=clock_timestamp(),withdrawal_reason='测试' WHERE id=%s", (detail.id,))
            elif state == 'exited':
                cursor.execute("UPDATE papers SET exited_at=clock_timestamp(),exit_reason='测试',exited_by=%s WHERE id=%s", (user_id, detail.id))
            else:
                cursor.execute('INSERT INTO review_assignment_plans(conference_id,first_published_at,published_by) VALUES (%s,clock_timestamp(),%s)', (conference_id, user_id))
    assert not client.get(f'/api/papers/{detail.id}').json()['can_edit']
    response = client.put(f'/api/papers/{detail.id}', headers=headers, json=edit_data(detail).model_dump())
    assert response.status_code == 409 and response.json()['code'] == 'PAPER_LOCKED'
