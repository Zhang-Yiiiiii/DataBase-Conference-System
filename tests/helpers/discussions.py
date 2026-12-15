from tests.helpers.auth import TestEnvironment
from tests.helpers.initial_reviews import complete
from tests.helpers.review_workspace import open_time, published


def prepare(environment: TestEnvironment) -> tuple[int,int,list[int],list[int]]:
    """一份已提交初审，一份草稿，尚未进入回复阶段。"""
    app,_,_,_=environment
    cid,pid,users,tasks=published(environment)
    open_time(environment,cid)
    for index,task in enumerate(tasks):
        _,etag=app.state.initial_review_service.read(task,users[index])
        app.state.initial_review_service.save(task,users[index],complete(),etag,submit=index==0)
    return cid,pid,users,tasks


def rebuttal_time(environment: TestEnvironment,cid: int) -> None:
    """推进到回复阶段，保留三天回复时间。"""
    with environment[2].transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute("""UPDATE conferences SET initial_review_due_at=clock_timestamp()-INTERVAL '30 minutes',
                rebuttal_starts_at=clock_timestamp()-INTERVAL '10 minutes',rebuttal_due_at=clock_timestamp()+INTERVAL '3 days',
                reassessment_due_at=clock_timestamp()+INTERVAL '5 days',decision_publish_at=clock_timestamp()+INTERVAL '6 days',
                final_due_at=clock_timestamp()+INTERVAL '10 days' WHERE id=%s""",(cid,))
