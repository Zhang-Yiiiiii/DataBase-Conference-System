import hashlib
from datetime import datetime
from pydantic import BaseModel,ConfigDict,Field
from psycopg2.extensions import connection as DatabaseConnection
from psycopg2.extras import RealDictCursor
from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.reviews.initial_schemas import Recommendation,InitialReviewContext
from app.modules.reviews.initial_repository import InitialReviewRepository
from app.modules.reviews.initial_service import InitialReviewService


class ReassessmentForm(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    recommendation: Recommendation
    reason: str = Field(min_length=1,max_length=20000)


class ReassessmentRecord(ReassessmentForm):
    task_id: int
    submitted_at: datetime
    updated_at: datetime


class ReassessmentWindow(BaseModel):
    starts_at: datetime
    due_at: datetime
    initial_published_at: datetime | None
    decision_published_at: datetime | None


class ReassessmentResponse(BaseModel):
    task_id: str
    form: ReassessmentForm | None
    submitted_at: datetime | None
    starts_at: datetime
    due_at: datetime
    can_edit: bool
    lock_reason: str | None


class ReassessmentRepository:
    def window(self, connection: DatabaseConnection, task_id: int) -> ReassessmentWindow:
        """初审服务已锁定任务，读取本论文的有效复评窗口和发布事实。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute('''SELECT COALESCE(p.special_rebuttal_due_at,c.rebuttal_due_at) AS starts_at,
                COALESCE(p.special_reassessment_due_at,c.reassessment_due_at) AS due_at,
                r.published_at AS initial_published_at,d.published_at AS decision_published_at
                FROM review_tasks t JOIN papers p ON p.id=t.paper_id JOIN conferences c ON c.id=p.conference_id
                LEFT JOIN initial_reviews r ON r.task_id=t.id LEFT JOIN paper_decisions d ON d.paper_id=p.id
                WHERE t.id=%s''',(task_id,))
            return ReassessmentWindow.model_validate(cursor.fetchone())

    def find(self, connection: DatabaseConnection, task_id: int) -> ReassessmentRecord | None:
        """读取独立复评记录，初审内容保持原样。"""
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute('SELECT * FROM review_reassessments WHERE task_id=%s',(task_id,))
            row=cursor.fetchone()
            return ReassessmentRecord.model_validate(row) if row else None

    def save(self, connection: DatabaseConnection, task_id: int, form: ReassessmentForm, now: datetime, exists: bool) -> None:
        """新增或更新复评，修改时保留首次提交时间。

        form是已校验的建议和理由；now是本次操作时间；exists表示已有复评记录。
        connection沿用服务层事务，保存失败时一起回滚。
        """
        with connection.cursor() as cursor:
            if exists:
                cursor.execute("UPDATE review_reassessments SET recommendation=%s,reason=%s,updated_at=GREATEST(%s,updated_at+INTERVAL '1 microsecond') WHERE task_id=%s",(form.recommendation,form.reason,now,task_id))
            else:
                cursor.execute('INSERT INTO review_reassessments(task_id,recommendation,reason,submitted_at,updated_at) VALUES (%s,%s,%s,%s,%s)',(task_id,form.recommendation,form.reason,now,now))


class ReassessmentService:
    def __init__(self, database: Database, repository: ReassessmentRepository) -> None:
        self.database=database
        self.repository=repository
        self.initial=InitialReviewRepository()

    @staticmethod
    def etag(context: InitialReviewContext, window: ReassessmentWindow, record: ReassessmentRecord | None) -> str:
        """窗口和复评内容一起构成版本，延期后旧页面需要重载。"""
        content=context.model_dump_json()+window.model_dump_json()+(record.model_dump_json() if record else 'empty')
        return '"'+hashlib.sha256(content.encode()).hexdigest()+'"'

    @staticmethod
    def response(context: InitialReviewContext, window: ReassessmentWindow, record: ReassessmentRecord | None,
                 now: datetime) -> ReassessmentResponse:
        """回复结束时开放复评，到截止时锁定；未发布初审的任务不能直接复评。"""
        reason=None
        if context.stopped: reason='论文已停止评审'
        elif window.decision_published_at: reason='录用结果已发布'
        elif window.initial_published_at is None: reason='初审意见尚未发布'
        elif now<window.starts_at: reason='作者回复尚未结束'
        elif now>=window.due_at: reason='复评截止时间已到'
        form=ReassessmentForm(recommendation=record.recommendation,reason=record.reason) if record else None
        return ReassessmentResponse(task_id=str(context.task_id),form=form,submitted_at=record.submitted_at if record else None,
            starts_at=window.starts_at,due_at=window.due_at,can_edit=reason is None,lock_reason=reason)

    def process(self, task_id: int, user_id: int, form: ReassessmentForm | None = None,
                expected_etag: str | None = None) -> tuple[ReassessmentResponse,str]:
        """读取或保存本人复评意见（权限、复评窗口与乐观锁版本在同一事务内校验）。

        保存时不要求作者在 rebuttal 阶段曾经回复；独立记录不覆写原初审表。

        Args:
            task_id: 目标评审任务编号。
            user_id: 当前登录审稿人用户编号。
            form: 复评建议与理由表单；为 None 时仅执行读取。
            expected_etag: 写入时必传的乐观锁版本（覆盖窗口与已有复评内容）。

        Returns:
            二元组 (state, etag)：
                - state: 当前复评内容、有效窗口与可编辑状态。
                - etag: 最新状态对应的乐观锁版本号。

        Raises:
            BusinessError: 任务未开放或无权访问(404)、复评已锁定或版本冲突(409)时抛出。
        """
        with self.database.transaction() as connection:
            context=self.initial.context(connection,task_id,user_id)
            now=self.database.now(connection)
            InitialReviewService.require_open(context,now)
            assert context is not None
            window=self.repository.window(connection,task_id)
            record=self.repository.find(connection,task_id)
            state=self.response(context,window,record,now)
            if form is not None:
                if not state.can_edit:
                    raise BusinessError('REASSESSMENT_LOCKED',state.lock_reason or '复评已锁定',409)
                if expected_etag!=self.etag(context,window,record):
                    raise BusinessError('REASSESSMENT_CONFLICT','复评或期限已变化，请重新加载',409)
                # 写入后重新读取并刷新状态，以计算包含新 updated_at 的 ETag
                self.repository.save(connection,task_id,form,now,record is not None)
                record=self.repository.find(connection,task_id)
                state=self.response(context,window,record,now)
            return state,self.etag(context,window,record)
