import hashlib
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field
from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.reviews.initial_repository import InitialReviewRepository
from app.modules.reviews.initial_schemas import InitialReviewContext, Recommendation
from app.modules.reviews.initial_service import InitialReviewService


class ReassessmentForm(BaseModel):
    """审稿人复评提交表单（最终建议 + 复评理由）。"""

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    recommendation: Recommendation
    reason: str = Field(min_length=1, max_length=20000)


class ReassessmentRecord(ReassessmentForm):
    """数据库 review_reassessments 表中的复评记录。"""

    task_id: int
    submitted_at: datetime
    updated_at: datetime


class ReassessmentWindow(BaseModel):
    """单篇论文的有效复评起止窗口及关联发布状态。"""

    starts_at: datetime
    due_at: datetime
    initial_published_at: datetime | None
    decision_published_at: datetime | None


class ReassessmentResponse(BaseModel):
    """返回给审稿人前端的复评状态、窗口与表单内容。"""

    task_id: str
    form: ReassessmentForm | None
    submitted_at: datetime | None
    starts_at: datetime
    due_at: datetime
    can_edit: bool
    lock_reason: str | None


class ReassessmentRepository:
    def window(self, connection: DatabaseConnection, task_id: int) -> ReassessmentWindow:
        """读取本任务的有效复评窗口（优先取论文例外延期，否则沿用会议默认时间）。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                '''
                SELECT COALESCE(p.special_rebuttal_due_at, c.rebuttal_due_at) AS starts_at,
                       COALESCE(p.special_reassessment_due_at, c.reassessment_due_at) AS due_at,
                       r.published_at AS initial_published_at,
                       d.published_at AS decision_published_at
                FROM review_tasks t
                JOIN papers p ON p.id = t.paper_id
                JOIN conferences c ON c.id = p.conference_id
                LEFT JOIN initial_reviews r ON r.task_id = t.id
                LEFT JOIN paper_decisions d ON d.paper_id = p.id
                WHERE t.id = %s
                ''',
                (task_id,),
            )
            return ReassessmentWindow.model_validate(cursor.fetchone())

    def find(self, connection: DatabaseConnection, task_id: int) -> ReassessmentRecord | None:
        """读取独立复评记录，原初审表内容始终保持不变。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute('SELECT * FROM review_reassessments WHERE task_id = %s', (task_id,))
            row = cursor.fetchone()
            return ReassessmentRecord.model_validate(row) if row else None

    def save(self, connection: DatabaseConnection, task_id: int, form: ReassessmentForm, now: datetime, exists: bool) -> None:
        """新增或更新复评记录；修改时保留首次提交时间 submitted_at。"""
        with connection.cursor() as cursor:
            if exists:
                cursor.execute(
                    """
                    UPDATE review_reassessments
                    SET recommendation = %s,
                        reason = %s,
                        updated_at = GREATEST(%s, updated_at + INTERVAL '1 microsecond')
                    WHERE task_id = %s
                    """,
                    (form.recommendation, form.reason, now, task_id),
                )
            else:
                cursor.execute(
                    '''
                    INSERT INTO review_reassessments(task_id, recommendation, reason, submitted_at, updated_at)
                    VALUES (%s, %s, %s, %s, %s)
                    ''',
                    (task_id, form.recommendation, form.reason, now, now),
                )


class ReassessmentService:
    def __init__(self, database: Database, repository: ReassessmentRepository) -> None:
        self.database = database
        self.repository = repository
        self.initial = InitialReviewRepository()  # 复用初审仓库的任务锁定与归属查询

    @staticmethod
    def etag(context: InitialReviewContext, window: ReassessmentWindow, record: ReassessmentRecord | None) -> str:
        """将任务上下文、复评窗口与当前复评内容拼在一起算 SHA-256，防止过期页面覆盖。"""
        content = context.model_dump_json() + window.model_dump_json() + (record.model_dump_json() if record else 'empty')
        return '"' + hashlib.sha256(content.encode()).hexdigest() + '"'

    @staticmethod
    def response(
        context: InitialReviewContext,
        window: ReassessmentWindow,
        record: ReassessmentRecord | None,
        now: datetime,
    ) -> ReassessmentResponse:
        """按时间窗口和前置发布状态计算复评是否可编辑。"""
        # 1. 依次检查 5 种锁定情形（必须初审已发布、回复已结束、复评未截止且结果未发布）
        reason = None
        if context.stopped:
            reason = '论文已停止评审'
        elif window.decision_published_at:
            reason = '录用结果已发布'
        elif window.initial_published_at is None:
            reason = '初审意见尚未发布'  # 未发布初审的任务不能跳过初审直接复评
        elif now < window.starts_at:
            reason = '作者回复尚未结束'
        elif now >= window.due_at:
            reason = '复评截止时间已到'

        # 2. 组装返回给前端的复评表单与窗口信息
        form = ReassessmentForm(recommendation=record.recommendation, reason=record.reason) if record else None
        return ReassessmentResponse(
            task_id=str(context.task_id),
            form=form,
            submitted_at=record.submitted_at if record else None,
            starts_at=window.starts_at,
            due_at=window.due_at,
            can_edit=reason is None,
            lock_reason=reason,
        )

    def process(
        self,
        task_id: int,
        user_id: int,
        form: ReassessmentForm | None = None,
        expected_etag: str | None = None,
    ) -> tuple[ReassessmentResponse, str]:
        """读取或保存本人复评意见（权限、复评窗口与乐观锁版本在同一事务内校验）。

        form 为 None 时只读；非空时执行保存（不要求作者在 rebuttal 阶段必须回复过）。
        """
        with self.database.transaction() as connection:
            # 1. 锁定任务并校验当前审稿人权限与任务开放状态
            context = self.initial.context(connection, task_id, user_id)
            now = self.database.now(connection)
            InitialReviewService.require_open(context, now)
            assert context is not None

            # 2. 读取有效复评窗口、已有复评记录并计算当前状态
            window = self.repository.window(connection, task_id)
            record = self.repository.find(connection, task_id)
            state = self.response(context, window, record, now)

            # 3. 写操作分支：校验未锁定与乐观锁版本，落库后重新读取以刷新 ETag
            if form is not None:
                if not state.can_edit:
                    raise BusinessError('REASSESSMENT_LOCKED', state.lock_reason or '复评已锁定', 409)
                if expected_etag != self.etag(context, window, record):
                    raise BusinessError('REASSESSMENT_CONFLICT', '复评或期限已变化，请重新加载', 409)

                self.repository.save(connection, task_id, form, now, record is not None)
                record = self.repository.find(connection, task_id)
                state = self.response(context, window, record, now)

            return state, self.etag(context, window, record)
