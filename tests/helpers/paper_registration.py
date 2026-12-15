from psycopg2 import sql

from app.modules.papers.schemas import PaperCreate
from tests.helpers.auth import TestEnvironment
from tests.helpers.conference_timeline import prepare
from tests.helpers.paper_schemas import registration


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
