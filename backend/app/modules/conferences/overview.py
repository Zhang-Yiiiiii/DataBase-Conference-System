"""提供会议管理的阶段与待办统计。"""

from fastapi import APIRouter, Depends, Path, Request, Response
from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor
from pydantic import BaseModel

from app.modules.auth.dependencies import get_current_user
from app.modules.auth.types import SessionUser
from app.modules.papers.lifecycle import PaperLifecycleService
from app.modules.schedule.service import ScheduleService
from app.core.constants import MAX_BIGINT


class ConferenceOverview(BaseModel):
    """汇总会议的当前阶段、审稿缺额及待办事项。

    Attributes:
        phase: 会议当前所处的业务阶段。
        paper_count: 会议当前纳入统计的论文数量。
        assignment_shortage: 会议尚未满足计划的审稿任务缺额。
        initial_reviews_pending: 尚待审稿人提交初审的任务数。
        finals_pending: 等待管理员检查的定稿数量。
        registration_count: 当前会议有效的参会报名数量。
        mail_attention: 需要管理员核查或重试的邮件数量。
    """
    phase: str = ''
    paper_count: int
    assignment_shortage: int
    initial_reviews_pending: int
    finals_pending: int
    registration_count: int
    mail_attention: int


class OverviewRepository:
    """访问会议管理所需的数据库记录。"""
    def counts(
        self,
        connection: DatabaseConnection,
        conference_id: int,
    ) -> ConferenceOverview:
        """按当前有效论文统计缺额、待初审和待定稿检查，报名只计有效记录。

        Args:
            connection: 调用方当前的数据库连接。
            conference_id: 目标会议的编号。

        Returns:
            会议当前阶段及论文、评审、报名和邮件的待办统计。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            # 一次查询汇总各项待办计数，保证同一事务快照口径一致
            cursor.execute(
                '''
                SELECT
                    (
                        SELECT count(*)
                        FROM papers p
                        WHERE p.conference_id = c.id
                          AND p.deleted_at IS NULL
                    ) AS paper_count,
                    (
                        SELECT COALESCE(
                            sum(
                                GREATEST(
                                    c.target_review_count - (
                                        SELECT count(*)
                                        FROM review_tasks t
                                        WHERE t.paper_id = p.id
                                    ),
                                    0
                                )
                            ),
                            0
                        )
                        FROM papers p
                        WHERE p.conference_id = c.id
                          AND p.eligibility = 'eligible'
                          AND p.deleted_at IS NULL
                          AND p.withdrawn_at IS NULL
                          AND p.exited_at IS NULL
                    ) AS assignment_shortage,
                    (
                        SELECT count(*)
                        FROM review_tasks t
                        JOIN papers p ON p.id = t.paper_id
                        LEFT JOIN initial_reviews r ON r.task_id = t.id
                        WHERE t.conference_id = c.id
                          AND t.published_at <= clock_timestamp()
                          AND c.review_starts_at <= clock_timestamp()
                          AND p.deleted_at IS NULL
                          AND p.withdrawn_at IS NULL
                          AND p.exited_at IS NULL
                          AND r.submitted_at IS NULL
                    ) AS initial_reviews_pending,
                    (
                        SELECT count(*)
                        FROM final_submissions f
                        JOIN papers p ON p.id = f.paper_id
                        WHERE p.conference_id = c.id
                          AND p.deleted_at IS NULL
                          AND p.withdrawn_at IS NULL
                          AND p.exited_at IS NULL
                          AND f.submitted_at IS NOT NULL
                          AND NOT EXISTS (
                              SELECT 1
                              FROM final_checks k
                              WHERE k.paper_id = p.id
                                AND k.checked_version = f.content_version
                          )
                    ) AS finals_pending,
                    (
                        SELECT count(*)
                        FROM conference_registrations r
                        WHERE r.conference_id = c.id
                          AND r.status = 'active'
                    ) AS registration_count,
                    (
                        SELECT count(*)
                        FROM email_tasks e
                        JOIN notifications n ON n.id = e.notification_id
                        WHERE n.conference_id = c.id
                          AND e.status IN ('failed', 'uncertain')
                    ) AS mail_attention
                FROM conferences c
                WHERE c.id = %s
                ''',
                (conference_id,),
            )
            row = cursor.fetchone()
            assert row is not None
            return ConferenceOverview.model_validate(row)


class OverviewService:
    """处理会议管理的业务操作。

    Attributes:
        schedule: 提供会议日程及活动冲突检查的服务。
        papers: 本次业务操作涉及的论文资料或分配候选论文。
        repository: 负责当前模块与数据库读写的业务仓储。
    """
    def __init__(
        self,
        schedule: ScheduleService,
        papers: PaperLifecycleService,
    ) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            schedule: 提供会议日程及活动冲突检查的服务。
            papers: 本次业务操作涉及的论文资料或分配候选论文。
        """
        self.schedule = schedule
        self.papers = papers
        self.repository = OverviewRepository()

    def read(self, conference_id: int, user_id: int) -> ConferenceOverview:
        """权限通过后读取阶段和待办数量；报名窗口独立于论文阶段。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。

        Returns:
            当前会议所处阶段、参会报名窗口和各类待办数量。
        """
        with self.schedule.database.transaction() as connection:
            # 校验管理权限并锁定会议行，确保截稿检查与计数一致
            current = self.schedule.lock_conference(connection, conference_id, user_id)
            now = self.schedule.database.now(connection)

            # 截稿后先补齐待检论文的送审资格，再统计缺额
            if current.paper_due_at is not None and now >= current.paper_due_at:
                self.papers.check_pending(connection, conference_id)

            result = self.repository.counts(connection, conference_id)

            # 按时间节点顺序推进，取最后一个已到达的阶段作为当前阶段
            result.phase = '会前准备'
            phase_boundaries = [
                ('submission_opens_at', '投稿'),
                ('abstract_due_at', '正文完善'),
                ('paper_due_at', '送审准备'),
                ('review_starts_at', '初审'),
                ('rebuttal_starts_at', '作者讨论'),
                ('rebuttal_due_at', '复评'),
                ('decision_publish_at', '录用结果与定稿'),
                ('starts_at', '会议进行中'),
                ('ends_at', '会议已结束'),
            ]
            for field, label in phase_boundaries:
                boundary = getattr(current, field)
                if boundary is not None and now >= boundary:
                    result.phase = label

            return result


router = APIRouter(prefix='/api/manage/conferences', tags=['会议概览'])


@router.get('/{conference_id}/overview', response_model=ConferenceOverview)
def overview(
    request: Request,
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
) -> ConferenceOverview:
    """会议管理首页读取阶段和待办统计。

    Args:
        request: 当前 HTTP 请求。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。

    Returns:
        会议当前阶段及论文、评审、报名和邮件的待办统计。
    """
    response.headers['Cache-Control'] = 'no-store'  # 禁止缓存实时待办计数
    service: OverviewService = request.app.state.overview_service
    return service.read(conference_id, user['id'])
