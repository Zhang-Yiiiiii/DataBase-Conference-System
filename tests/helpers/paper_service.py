from app.modules.conferences.schemas import ConferenceTimeline


def conference() -> ConferenceTimeline:
    """构造北京时间11月1日8点开放、11月2日8点停止登记的会议。"""
    return ConferenceTimeline.model_validate({
        'id': '1', 'name': '测试会议', 'is_published': True,
        'published_at': '2026-10-31T00:00:00Z', 'updated_at': '2026-10-31T00:00:00Z',
        'submission_opens_at': '2026-11-01T08:00:00+08:00',
        'abstract_due_at': '2026-11-02T08:00:00+08:00',
        'paper_due_at': '2026-11-03T08:00:00+08:00',
    })
