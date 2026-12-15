from app.modules.conferences.schemas import ConferenceCreate
from tests.helpers.auth import ORIGIN, TestEnvironment, login


def full_timeline() -> dict[str, str]:
    """生成完整时间样例，包含两处允许相同的阶段衔接。"""
    return {
        "submission_opens_at": "2026-11-01T08:00:00+08:00",
        "abstract_due_at": "2026-11-02T08:00:00+08:00",
        "paper_due_at": "2026-11-03T08:00:00+08:00",
        "review_starts_at": "2026-11-04T08:00:00+08:00",
        "initial_review_due_at": "2026-11-05T08:00:00+08:00",
        "rebuttal_starts_at": "2026-11-05T08:00:00+08:00",
        "rebuttal_due_at": "2026-11-06T08:00:00+08:00",
        "reassessment_due_at": "2026-11-07T08:00:00+08:00",
        "decision_publish_at": "2026-11-07T08:00:00+08:00",
        "final_due_at": "2026-11-08T08:00:00+08:00",
        "registration_opens_at": "2026-11-01T08:00:00+08:00",
        "registration_due_at": "2026-11-20T08:00:00+08:00",
        "starts_at": "2026-12-01T08:00:00+08:00",
        "ends_at": "2026-12-02T08:00:00+08:00",
    }


def prepare(environment: TestEnvironment) -> tuple[int, dict[str, str]]:
    """创建未发布会议并登录其管理员，返回编号及写请求校验头。"""
    app, client, database, user_id = environment
    conference_id = app.state.conference_service.create_conference(ConferenceCreate(name="时间线会议", admin_user_ids=[user_id]))
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE users SET must_change_password=FALSE WHERE id=%s", (user_id,))
    session = login(client).json()
    return conference_id, {**ORIGIN, "X-CSRF-Token": session["csrf_token"]}
