import pytest
from psycopg2 import sql
from psycopg2.extensions import connection as DatabaseConnection

from app.core.errors import BusinessError
from app.modules.papers.schemas import PaperCreate, PaperKeywordInput
from app.modules.papers.service import PaperService
from test_auth import TestEnvironment, environment
from test_conference_timeline import prepare
from test_paper_schemas import registration


def ready(environment: TestEnvironment) -> tuple[int, PaperCreate]:
    """准备当前可登记的会议和资料完整的提交人，时间相对数据库当前时刻设置。"""
    _, _, database, user_id = environment
    conference_id, _ = prepare(environment)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            dates = {'submission_opens_at': -1, 'abstract_due_at': 1, 'paper_due_at': 2,
                     'review_starts_at': 3, 'initial_review_due_at': 4, 'rebuttal_starts_at': 5,
                     'rebuttal_due_at': 6, 'reassessment_due_at': 7, 'decision_publish_at': 8,
                     'final_due_at': 9, 'registration_opens_at': -1, 'registration_due_at': 10,
                     'starts_at': 11, 'ends_at': 12}
            for field, days in dates.items():
                cursor.execute(sql.SQL("UPDATE conferences SET {}=clock_timestamp()+%s*INTERVAL '1 day' WHERE id=%s")
                               .format(sql.Identifier(field)), (days, conference_id))
            cursor.execute('UPDATE conferences SET is_published=TRUE,published_at=clock_timestamp() WHERE id=%s', (conference_id,))
            cursor.execute("""UPDATE users SET name='张三',gender='undisclosed',education='本科',
                professional_title='无',phone='123',institution='大学',department='学院',postal_code='510006',
                email_verified_at=clock_timestamp() WHERE id=%s""", (user_id,))
    data = registration().model_dump()
    data['authors'][0]['email'] = 'learner@example.com'
    return conference_id, PaperCreate.model_validate(data)


def test_register_author_binding(environment: TestEnvironment) -> None:
    """真实事务登记并区分已验证、未验证和未注册的合作者。"""
    app, _, database, user_id = environment
    conference_id, model = ready(environment)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            for email, verified in [('verified@example.com', True), ('unverified@example.com', False)]:
                cursor.execute("""INSERT INTO users(email,password_hash,email_verified_at)
                    VALUES (%s,'test-hash',CASE WHEN %s THEN clock_timestamp() ELSE NULL END)""", (email, verified))
    data = model.model_dump()
    for order, email in enumerate(['verified@example.com', 'unverified@example.com', 'unregistered@example.com'], start=2):
        data['authors'].append({**data['authors'][0], 'email': email, 'author_order': order, 'corresponding_order': None})
    result = app.state.paper_service.register(conference_id, user_id, PaperCreate.model_validate(data))
    assert isinstance(result.id, str) and len(result.paper_number) == 16
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT user_id FROM paper_authors WHERE paper_id=%s ORDER BY author_order', (result.id,))
            rows = cursor.fetchall()
            assert rows[0] == (user_id,) and rows[1][0] is not None and rows[2:] == [(None,), (None,)]
            cursor.execute('SELECT COUNT(*) FROM paper_keywords WHERE paper_id=%s', (result.id,))
            assert cursor.fetchone() == (3,)


def test_register_number_collision(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    """编号碰撞后回滚并重新生成，重复三次返回明确错误而不留下额外论文。"""
    app, _, database, user_id = environment
    conference_id, data = ready(environment)
    numbers = iter(['a' * 16, 'a' * 16, 'b' * 16])
    monkeypatch.setattr('app.modules.papers.service.secrets.token_hex', lambda size: next(numbers))
    service: PaperService = app.state.paper_service
    first = service.register(conference_id, user_id, data)
    second = service.register(conference_id, user_id, data)
    assert first.paper_number == 'A' * 16 and second.paper_number == 'B' * 16
    monkeypatch.setattr('app.modules.papers.service.secrets.token_hex', lambda size: 'a' * 16)
    with pytest.raises(BusinessError) as caught:
        service.register(conference_id, user_id, data)
    assert caught.value.code == 'PAPER_NUMBER_UNAVAILABLE'
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM papers')
            assert cursor.fetchone() == (2,)


def test_register_rolls_back_late_failure(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    """写入关键词后抛出异常，确认整份登记回滚。"""
    app, _, database, user_id = environment
    conference_id, data = ready(environment)
    service: PaperService = app.state.paper_service
    original = service.repository.create_keywords

    def fail(connection: DatabaseConnection, paper_id: int, keywords: list[PaperKeywordInput]) -> None:
        """模拟最后一步写入完成后发生异常。"""
        original(connection, paper_id, keywords)
        raise RuntimeError('模拟失败')

    monkeypatch.setattr(service.repository, 'create_keywords', fail)
    with pytest.raises(RuntimeError, match='模拟失败'):
        service.register(conference_id, user_id, data)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM papers')
            assert cursor.fetchone() == (0,)
            cursor.execute('SELECT COUNT(*) FROM paper_authors')
            assert cursor.fetchone() == (0,)
            cursor.execute('SELECT COUNT(*) FROM paper_keywords')
            assert cursor.fetchone() == (0,)


@pytest.mark.parametrize('case', ['closed', 'missing_profile', 'not_author', 'file', 'missing_conference'])
def test_register_rejected_without_writes(environment: TestEnvironment, case: str) -> None:
    """业务前提不满足时不生成论文，文件能力未接入时不接收文件关联。"""
    app, _, database, user_id = environment
    conference_id, data = ready(environment)
    expected = {'closed': 'REGISTRATION_CLOSED', 'missing_profile': 'PROFILE_INCOMPLETE',
                'not_author': 'SUBMITTER_NOT_AUTHOR', 'file': 'FILE_NOT_FOUND',
                'missing_conference': 'CONFERENCE_NOT_FOUND'}[case]
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            if case == 'closed':
                cursor.execute("UPDATE conferences SET abstract_due_at=clock_timestamp()-INTERVAL '1 second' WHERE id=%s", (conference_id,))
            elif case == 'missing_profile':
                cursor.execute('UPDATE users SET phone=NULL WHERE id=%s', (user_id,))
    if case == 'not_author':
        data = registration()
    elif case == 'file':
        data = data.model_copy(update={'body_file_id': '1'})
    elif case == 'missing_conference':
        conference_id = 99999
    with pytest.raises(BusinessError) as caught:
        app.state.paper_service.register(conference_id, user_id, data)
    assert caught.value.code == expected
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM papers')
            assert cursor.fetchone() == (0,)
