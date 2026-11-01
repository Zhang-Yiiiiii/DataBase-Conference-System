from concurrent.futures import ThreadPoolExecutor

import pytest
from psycopg2.extensions import connection as DatabaseConnection

from app.core.errors import BusinessError
from app.modules.assignments.types import Assignment, AssignmentSnapshot
from app.modules.reviewers.schemas import ReviewerProfileUpdate, ReviewerKeyword
from test_auth import TestEnvironment, environment
from test_paper_lifecycle import registered, expire
from test_reviewers import form


def prepare(environment: TestEnvironment) -> tuple[int, int, list[int]]:
    """准备正文齐全的论文和两位各容量1的专家，截止资格尚未检查。"""
    app, _, database, operator = environment
    conference_id, paper_id, _ = registered(environment)
    reviewers: list[int] = []
    for email in ('a@example.com', 'b@example.com'):
        saved = app.state.reviewer_service.add(conference_id, operator, form(email))
        uid = int(saved.reviewer.user_id)
        current = app.state.reviewer_service.profile(conference_id, uid)
        data = ReviewerProfileUpdate(review_capacity=1, keywords=[ReviewerKeyword(keyword_zh='数据库', keyword_en='Database')])
        app.state.reviewer_service.update_profile(conference_id, uid, data, app.state.reviewer_service.profile_etag(conference_id, uid, current))
        reviewers.append(uid)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE conferences SET target_review_count=2 WHERE id=%s', (conference_id,))
    return conference_id, int(paper_id), reviewers


def test_generate_persist_regenerate_and_access(environment: TestEnvironment) -> None:
    """查询真实资料并补查资格，生成只保存草案，再次生成不叠加旧任务容量。"""
    app, _, database, operator = environment
    cid, pid, reviewers = prepare(environment)
    service = app.state.assignment_service
    before = service.get_plan(cid, operator)
    with pytest.raises(BusinessError) as early:
        service.generate(cid, operator, before.etag)
    assert early.value.code == 'ASSIGNMENT_NOT_OPEN'
    expire(environment, cid)
    current = service.get_plan(cid, operator)
    assert not current.tasks and current.shortages[0].missing == 2
    saved = service.generate(cid, operator, current.etag)
    assert {task.reviewer_id for task in saved.tasks} == set(reviewers)
    assert all(task.paper_id == pid and task.published_at is None for task in saved.tasks)
    assert not saved.shortages and saved.etag != current.etag
    assert service.get_plan(cid, operator) == saved
    with pytest.raises(BusinessError) as stale:
        service.generate(cid, operator, current.etag)
    assert stale.value.code == 'ASSIGNMENT_CONFLICT'
    regenerated = service.generate(cid, operator, saved.etag)
    assert len(regenerated.tasks) == 2
    assert {task.id for task in regenerated.tasks}.isdisjoint(task.id for task in saved.tasks)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('SELECT first_published_at,published_by FROM review_assignment_plans WHERE conference_id=%s', (cid,))
            assert cursor.fetchone() == (None, None)
    with pytest.raises(BusinessError) as denied:
        service.generate(cid, reviewers[0], regenerated.etag)
    assert denied.value.status_code == 403


def test_snapshot_conflicts_and_changed_basis(environment: TestEnvironment) -> None:
    """真实署名邮箱和人工回避共同排除候选，依据变更要求重新加载。"""
    app, _, database, operator = environment
    cid, pid, reviewers = prepare(environment)
    expire(environment, cid)
    service = app.state.assignment_service
    current = service.get_plan(cid, operator)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("INSERT INTO paper_reviewer_conflicts(paper_id,conference_id,reviewer_id,reason,created_by) VALUES (%s,%s,%s,'回避测试',%s)", (pid, cid, reviewers[0], operator))
            cursor.execute("UPDATE paper_authors SET email='b@example.com',user_id=NULL WHERE paper_id=%s", (pid,))
    with pytest.raises(BusinessError) as stale:
        service.generate(cid, operator, current.etag)
    assert stale.value.code == 'ASSIGNMENT_CONFLICT'
    saved = service.generate(cid, operator, service.get_plan(cid, operator).etag)
    assert not saved.tasks and saved.shortages[0].missing == 2


def test_fixed_published_and_history(environment: TestEnvironment) -> None:
    """已发布任务编号不变；撤稿历史任务保留且不再计缺额。"""
    app, _, database, operator = environment
    cid, pid, _ = prepare(environment)
    expire(environment, cid)
    service = app.state.assignment_service
    saved = service.generate(cid, operator, service.get_plan(cid, operator).etag)
    fixed = saved.tasks[0]
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE review_tasks SET published_at=clock_timestamp() WHERE id=%s', (fixed.id,))
    regenerated = service.generate(cid, operator, service.get_plan(cid, operator).etag)
    assert any(task.id == fixed.id and task.anonymous_code == fixed.anonymous_code for task in regenerated.tasks)
    assert len({task.anonymous_code for task in regenerated.tasks}) == 2
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET withdrawn_at=clock_timestamp(),withdrawal_reason='测试撤稿' WHERE id=%s", (pid,))
    history = service.generate(cid, operator, service.get_plan(cid, operator).etag)
    assert {task.id for task in history.tasks} == {task.id for task in regenerated.tasks}
    assert all(task.historical for task in history.tasks) and not history.shortages


def test_ineligible_pending_tasks_are_removed(environment: TestEnvironment) -> None:
    """延期后变得不完整的论文，重新生成时移除失效草案，保留论文。"""
    app, _, database, operator = environment
    cid, pid, _ = prepare(environment)
    expire(environment, cid)
    service = app.state.assignment_service
    service.generate(cid, operator, service.get_plan(cid, operator).etag)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET eligibility='ineligible' WHERE id=%s", (pid,))
    saved = service.generate(cid, operator, service.get_plan(cid, operator).etag)
    assert not saved.tasks and not saved.shortages


def test_rollback_and_concurrent_generation(environment: TestEnvironment, monkeypatch: pytest.MonkeyPatch) -> None:
    """重建中途失败保留旧任务；两个管理员用同版本生成只能一个成功。"""
    app, _, _, operator = environment
    cid, _, _ = prepare(environment)
    expire(environment, cid)
    service = app.state.assignment_service
    saved = service.generate(cid, operator, service.get_plan(cid, operator).etag)
    original = service.repository.replace_pending

    def fail(connection: DatabaseConnection, conference_id: int, snapshot: AssignmentSnapshot, assignments: tuple[Assignment, ...]) -> None:
        original(connection, conference_id, snapshot, assignments)
        raise RuntimeError('模拟提交前失败')

    monkeypatch.setattr(service.repository, 'replace_pending', fail)
    with pytest.raises(RuntimeError):
        service.generate(cid, operator, saved.etag)
    assert service.get_plan(cid, operator) == saved
    monkeypatch.setattr(service.repository, 'replace_pending', original)

    def generate(_: int) -> str:
        try:
            service.generate(cid, operator, saved.etag)
            return 'saved'
        except BusinessError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(generate, range(2))) == ['ASSIGNMENT_CONFLICT', 'saved']
