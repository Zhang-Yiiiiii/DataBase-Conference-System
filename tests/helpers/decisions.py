from app.modules.reviews.reassessment import ReassessmentForm
from tests.helpers.auth import TestEnvironment
from tests.helpers.discussions import prepare, rebuttal_time


def ready(environment: TestEnvironment) -> tuple[int,int,list[int],list[int]]:
    """第一位审稿人初审已发布，回复结束，复评尚未截止；第二位仍缺初审。"""
    app,_,database,_=environment
    cid,pid,users,tasks=prepare(environment)
    rebuttal_time(environment,cid)
    app.state.review_publication_service.check_due()
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET special_rebuttal_due_at=clock_timestamp()-INTERVAL '1 hour',special_reassessment_due_at=clock_timestamp()+INTERVAL '1 day',special_decision_publish_at=clock_timestamp()+INTERVAL '2 days' WHERE id=%s",(pid,))
    app.state.outbox.clear()
    return cid,pid,users,tasks


def finish_review(environment: TestEnvironment,pid: int,uid: int,tid: int) -> None:
    """完成一份复评，并推进到复评截止之后。"""
    app,_,database,_=environment
    _,etag=app.state.reassessment_service.process(tid,uid)
    app.state.reassessment_service.process(tid,uid,ReassessmentForm(recommendation='accept',reason='维持建议，补充解释合理。'),etag)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("UPDATE papers SET special_reassessment_due_at=clock_timestamp()-INTERVAL '2 seconds' WHERE id=%s",(pid,))
