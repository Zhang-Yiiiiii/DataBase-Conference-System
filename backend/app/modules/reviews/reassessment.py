"""提供论文评审的审稿复评查询及提交。"""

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
    """审稿人复评提交表单（最终建议 + 复评理由）。

    Attributes:
        recommendation: 审稿人给出的接收或拒稿建议档次。
        reason: 产生当前业务状态或执行操作的具体原因。
    """

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    recommendation: Recommendation
    reason: str = Field(min_length=1, max_length=20000)


class ReassessmentRecord(ReassessmentForm):
    """数据库 review_reassessments 表中的复评记录。

    Attributes:
        task_id: 目标审稿任务的编号。
        submitted_at: 业务表单正式提交的时间。
        updated_at: 该记录最近一次保存的时间。
    """

    task_id: int
    submitted_at: datetime
    updated_at: datetime


class ReassessmentWindow(BaseModel):
    """单篇论文的有效复评起止窗口及关联发布状态。

    Attributes:
        starts_at: 本条记录对应活动或业务窗口的开始时间。
        due_at: 当前操作适用的截止时间。
        initial_published_at: 初审意见的公开时间。
        decision_published_at: 录用决定实际上向作者公开的时间。
    """

    starts_at: datetime
    due_at: datetime
    initial_published_at: datetime | None
    decision_published_at: datetime | None


class ReassessmentResponse(BaseModel):
    """返回给审稿人前端的复评状态、窗口与表单内容。

    Attributes:
        task_id: 目标审稿任务的编号。
        form: 本次新增或更新所使用的业务表单。
        submitted_at: 业务表单正式提交的时间。
        starts_at: 本条记录对应活动或业务窗口的开始时间。
        due_at: 当前操作适用的截止时间。
        can_edit: 当前账号是否可以修改相应资料。
        lock_reason: 当前业务操作受限的说明，空值表示可操作。
    """

    task_id: str
    form: ReassessmentForm | None
    submitted_at: datetime | None
    starts_at: datetime
    due_at: datetime
    can_edit: bool
    lock_reason: str | None


class ReassessmentRepository:
    """访问论文评审所需的数据库记录。"""
    def window(self, connection: DatabaseConnection, task_id: int) -> ReassessmentWindow:
        """读取本任务的有效复评窗口（优先取论文例外延期，否则沿用会议默认时间）。

        Args:
            connection: 调用方当前的数据库连接。
            task_id: 目标审稿任务的编号。

        Returns:
            该项审稿任务实际适用的复评起止时间。
        """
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
        """读取独立复评记录，原初审表内容始终保持不变。

        Args:
            connection: 调用方当前的数据库连接。
            task_id: 目标审稿任务的编号。

        Returns:
            该任务的当前复评建议。尚未提交时返回 None。
        """
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute('SELECT * FROM review_reassessments WHERE task_id = %s', (task_id,))
            row = cursor.fetchone()
            return ReassessmentRecord.model_validate(row) if row else None

    def save(self, connection: DatabaseConnection, task_id: int, form: ReassessmentForm, now: datetime, exists: bool) -> None:
        """新增或更新复评记录；修改时保留首次提交时间 submitted_at。

        Args:
            connection: 调用方当前的数据库连接。
            task_id: 目标审稿任务的编号。
            form: 本次新增或更新所使用的业务表单。
            now: 判定业务窗口所使用的当前时间。
            exists: 是否已存在匹配的业务记录。
        """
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
    """处理论文评审的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
        initial: 查询或保存审稿初审表单的业务服务。
    """
    def __init__(self, database: Database, repository: ReassessmentRepository) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
        """
        self.database = database
        self.repository = repository
        self.initial = InitialReviewRepository()  # 复用初审仓库的任务锁定与归属查询

    @staticmethod
    def etag(context: InitialReviewContext, window: ReassessmentWindow, record: ReassessmentRecord | None) -> str:
        """生成可检测复评期限或意见变化的编辑版本。

        Args:
            context: 操作所需的论文、会议和任务上下文。
            window: 当前功能开放和截止的时间窗口。
            record: 当前关联的业务记录，空值表示尚未建立。

        Returns:
            根据当前业务状态生成的编辑版本。
        """
        content = context.model_dump_json() + window.model_dump_json() + (record.model_dump_json() if record else 'empty')
        return '"' + hashlib.sha256(content.encode()).hexdigest() + '"'

    @staticmethod
    def response(
        context: InitialReviewContext,
        window: ReassessmentWindow,
        record: ReassessmentRecord | None,
        now: datetime,
    ) -> ReassessmentResponse:
        """按时间窗口和前置发布状态计算复评是否可编辑。

        Args:
            context: 操作所需的论文、会议和任务上下文。
            window: 当前功能开放和截止的时间窗口。
            record: 当前关联的业务记录，空值表示尚未建立。
            now: 判定业务窗口所使用的当前时间。

        Returns:
            供界面展示的业务详情和当前可执行的操作。
        """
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
        """审稿人查看或提交本人任务的复评建议与理由。

        作者未发表回复时，审稿人仍可按复评窗口提交建议。

        Args:
            task_id: 目标审稿任务的编号。
            user_id: 目标用户账号的编号。
            form: 为 None 时查看复评，传入表单时正式提交或修改复评。
            expected_etag: 保存时使用最近一次读取的编辑版本，查询时可以省略。

        Returns:
            当前复评内容、开放时间和下次编辑使用的版本。

        Raises:
            BusinessError: 当前任务无法访问，或写入时复评窗口已关闭、尚未开放或版本冲突。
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
