from pydantic import BaseModel
from fastapi import APIRouter, Depends, Path, Request, Response
from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor
from app.modules.auth.dependencies import get_current_user
from app.modules.auth.types import SessionUser
from app.modules.schedule.service import ScheduleService
from app.modules.papers.lifecycle import PaperLifecycleService


class ConferenceOverview(BaseModel):
    phase: str = ''
    paper_count: int
    assignment_shortage: int
    initial_reviews_pending: int
    finals_pending: int
    registration_count: int
    mail_attention: int


class OverviewRepository:
    def counts(self, connection: DatabaseConnection, conference_id: int) -> ConferenceOverview:
        """按当前有效论文统计缺额、待初审和待定稿检查，报名只计有效记录。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute('''SELECT
                (SELECT count(*) FROM papers p WHERE p.conference_id=c.id AND p.deleted_at IS NULL) AS paper_count,
                (SELECT COALESCE(sum(GREATEST(c.target_review_count-(SELECT count(*) FROM review_tasks t WHERE t.paper_id=p.id),0)),0)
                 FROM papers p WHERE p.conference_id=c.id AND p.eligibility='eligible' AND p.deleted_at IS NULL AND p.withdrawn_at IS NULL AND p.exited_at IS NULL) AS assignment_shortage,
                (SELECT count(*) FROM review_tasks t JOIN papers p ON p.id=t.paper_id LEFT JOIN initial_reviews r ON r.task_id=t.id
                 WHERE t.conference_id=c.id AND t.published_at<=clock_timestamp() AND c.review_starts_at<=clock_timestamp()
                 AND p.deleted_at IS NULL AND p.withdrawn_at IS NULL AND p.exited_at IS NULL AND r.submitted_at IS NULL) AS initial_reviews_pending,
                (SELECT count(*) FROM final_submissions f JOIN papers p ON p.id=f.paper_id
                 WHERE p.conference_id=c.id AND p.deleted_at IS NULL AND p.withdrawn_at IS NULL AND p.exited_at IS NULL
                 AND f.submitted_at IS NOT NULL AND NOT EXISTS(SELECT 1 FROM final_checks k WHERE k.paper_id=p.id AND k.checked_version=f.content_version)) AS finals_pending,
                (SELECT count(*) FROM conference_registrations r WHERE r.conference_id=c.id AND r.status='active') AS registration_count,
                (SELECT count(*) FROM email_tasks e JOIN notifications n ON n.id=e.notification_id
                 WHERE n.conference_id=c.id AND e.status IN ('failed','uncertain')) AS mail_attention
                FROM conferences c WHERE c.id=%s''',(conference_id,))
            row = cursor.fetchone()
            assert row is not None
            return ConferenceOverview.model_validate(row)


class OverviewService:
    def __init__(self, schedule: ScheduleService, papers: PaperLifecycleService) -> None:
        self.schedule = schedule
        self.papers = papers
        self.repository = OverviewRepository()

    def read(self, conference_id: int, user_id: int) -> ConferenceOverview:
        """权限通过后读取阶段和待办数量；报名窗口独立于论文阶段。"""
        with self.schedule.database.transaction() as connection:
            current = self.schedule.lock_conference(connection,conference_id,user_id)
            now = self.schedule.database.now(connection)
            if current.paper_due_at is not None and now >= current.paper_due_at:
                self.papers.check_pending(connection,conference_id)
            result = self.repository.counts(connection,conference_id)
            result.phase = '会前准备'
            for field,label in [('submission_opens_at','投稿'),('abstract_due_at','正文完善'),('paper_due_at','送审准备'),
                                ('review_starts_at','初审'),('rebuttal_starts_at','作者讨论'),('rebuttal_due_at','复评'),
                                ('decision_publish_at','录用结果与定稿'),('starts_at','会议进行中'),('ends_at','会议已结束')]:
                boundary = getattr(current,field)
                if boundary is not None and now >= boundary:
                    result.phase = label
            return result


router = APIRouter(prefix='/api/manage/conferences',tags=['会议概览'])


@router.get('/{conference_id}/overview',response_model=ConferenceOverview)
def overview(request: Request, response: Response, conference_id: int = Path(ge=1,le=9223372036854775807),
             user: SessionUser = Depends(get_current_user)) -> ConferenceOverview:
    """会议管理首页读取阶段和待办统计。"""
    response.headers['Cache-Control'] = 'no-store'
    service: OverviewService = request.app.state.overview_service
    return service.read(conference_id,user['id'])
