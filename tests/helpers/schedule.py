from datetime import timedelta

from app.modules.schedule.schemas import ScheduleForm
from tests.helpers.auth import TestEnvironment
from tests.helpers.portal import prepare_publication


def ready(environment: TestEnvironment) -> tuple[int,int,list[str],ScheduleForm]:
    """准备两个管理员及三份报告，两份报告由同一嘉宾主讲。"""
    app,_,database,operator = environment
    cid,_,_ = prepare_publication(environment)
    with database.transaction() as connection:
        with connection.cursor() as cursor:
            cursor.execute('UPDATE conferences SET is_published=TRUE,published_at=clock_timestamp() WHERE id=%s',(cid,))
            cursor.execute("INSERT INTO users(email,password_hash,name,must_change_password) SELECT 'second@example.com',password_hash,'第二嘉宾',FALSE FROM users WHERE id=%s RETURNING id",(operator,))
            row = cursor.fetchone()
            assert row is not None
            second = int(row[0])
            cursor.execute('INSERT INTO conference_admins(conference_id,user_id) VALUES (%s,%s)',(cid,second))
            cursor.execute('INSERT INTO conference_guests(conference_id,user_id) VALUES (%s,%s),(%s,%s)',(cid,operator,cid,second))
            cursor.execute("INSERT INTO conference_topics(conference_id,name,is_published) VALUES (%s,'数据库专题',TRUE) RETURNING id",(cid,))
            row = cursor.fetchone()
            assert row is not None
            topic = int(row[0])
            talks = []
            for index,speaker in enumerate([operator,operator,second]):
                cursor.execute('INSERT INTO conference_talks(conference_id,topic_id,speaker_id,title,is_published) VALUES (%s,%s,%s,%s,TRUE) RETURNING id',
                               (cid,topic,speaker,f'报告{index+1}'))
                row = cursor.fetchone()
                assert row is not None
                talks.append(str(row[0]))
    timeline = app.state.conference_service.get_timeline(cid,operator)
    assert timeline.starts_at
    form = ScheduleForm(event_type='activity',name='开幕式',starts_at=timeline.starts_at,ends_at=timeline.starts_at+timedelta(hours=1),location='报告厅A',is_published=True)
    return cid,second,talks,form
