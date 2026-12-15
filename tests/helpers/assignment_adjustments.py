from tests.helpers.assignment_service import prepare
from tests.helpers.auth import ORIGIN, TestEnvironment
from tests.helpers.paper_lifecycle import expire


def setup(environment: TestEnvironment) -> tuple[int, int, list[int], dict[str, str]]:
    app, client, _, user_id = environment
    cid, pid, reviewers = prepare(environment)
    expire(environment, cid)
    plan = app.state.assignment_service.get_plan(cid, user_id)
    headers = {**ORIGIN, 'X-CSRF-Token': client.get('/api/auth/session').json()['csrf_token'], 'If-Match': plan.etag}
    return cid, pid, reviewers, headers
