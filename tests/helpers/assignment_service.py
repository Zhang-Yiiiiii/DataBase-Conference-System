from app.modules.reviewers.schemas import ReviewerKeyword, ReviewerProfileUpdate
from tests.helpers.auth import TestEnvironment
from tests.helpers.paper_lifecycle import registered
from tests.helpers.reviewers import form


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
