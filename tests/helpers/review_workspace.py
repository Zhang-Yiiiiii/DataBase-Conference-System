from tests.helpers.assignment_adjustments import setup
from tests.helpers.auth import TestEnvironment


def open_time(environment: TestEnvironment, cid: int) -> None:
    """将隔离测试会议推进到审稿阶段。"""
    _, _, database, _ = environment
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE conferences SET abstract_due_at=clock_timestamp()-INTERVAL '3 hours', paper_due_at=clock_timestamp()-INTERVAL '2 hours', review_starts_at=clock_timestamp()-INTERVAL '1 hour' WHERE id=%s", (cid,))


def published(environment: TestEnvironment) -> tuple[int, int, list[int], list[int]]:
    """准备两份已发布任务和可登录的审稿账号，尚未到审稿开始时间。"""
    app, _, database, operator = environment
    cid, pid, reviewers, headers = setup(environment)
    generated = app.state.assignment_service.generate(cid, operator, headers['If-Match'])
    result = app.state.assignment_service.publish(cid, operator, generated.etag)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE users SET must_change_password=FALSE,password_hash=(SELECT password_hash FROM users WHERE id=%s) WHERE id IN (%s,%s)', (operator,*reviewers))
            cursor.execute("UPDATE review_tasks SET published_at=clock_timestamp()-INTERVAL '2 seconds' WHERE conference_id=%s", (cid,))
    return cid, pid, reviewers, [task.id for task in result.tasks]
