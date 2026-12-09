"""定义论文初审的业务操作。"""

import hashlib
from datetime import datetime

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.reviews.initial_repository import InitialReviewRepository
from app.modules.reviews.initial_schemas import (
    InitialReviewContext,
    InitialReviewForm,
    InitialReviewRecord,
    InitialReviewResponse,
)


class InitialReviewService:
    """处理论文评审的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
    """
    def __init__(self, database: Database, repository: InitialReviewRepository) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
        """
        self.database = database
        self.repository = repository

    @staticmethod
    def etag(context: InitialReviewContext, record: InitialReviewRecord | None) -> str:
        """计算乐观锁版本：将任务期限与当前初审内容拼在一起算 SHA-256。

        Args:
            context: 操作所需的论文、会议和任务上下文。
            record: 当前关联的业务记录，空值表示尚未建立。

        Returns:
            根据当前业务状态生成的编辑版本。
        """
        content = context.model_dump_json() + (record.model_dump_json() if record else 'empty')  # 尚未保存草稿时用 'empty' 占位
        return '"' + hashlib.sha256(content.encode()).hexdigest() + '"'

    @staticmethod
    def response(context: InitialReviewContext, record: InitialReviewRecord | None, now: datetime) -> InitialReviewResponse:
        """根据当前时间、论文状态与发布事实推算前端展示状态和是否可编辑。

        Args:
            context: 操作所需的论文、会议和任务上下文。
            record: 当前关联的业务记录，空值表示尚未建立。
            now: 判定业务窗口所使用的当前时间。

        Returns:
            供界面展示的业务详情和当前可执行的操作。
        """
        # 1. 按优先级判断是否锁定编辑（论文停止 > 意见已发布 > 已过截止时间）
        reason = None
        if context.stopped:
            reason = '论文已撤稿或停止评审'
        elif record and record.published_at:
            reason = '初审意见已发布'
        elif now >= context.due_at:
            reason = '初审截止时间已到'

        # 2. 已有草稿/提交记录则回填表单，否则返回空白初始表单
        form = (
            InitialReviewForm.model_validate({field: getattr(record, field) for field in InitialReviewForm.model_fields})
            if record
            else InitialReviewForm()
        )

        return InitialReviewResponse(
            task_id=str(context.task_id),
            form=form,
            status='submitted' if record and record.submitted_at else 'draft' if record else 'not_started',  # 三态：已提交/草稿/未开始
            submitted_at=record.submitted_at if record else None,
            published_at=record.published_at if record else None,
            due_at=context.due_at,
            can_edit=reason is None,
            lock_reason=reason,
        )

    @staticmethod
    def validate_complete(form: InitialReviewForm) -> None:
        """校验正式初审表是否填写了各项评分、建议和意见。

        选择拒稿时至少选一项拒稿原因，录用建议不能带拒稿原因。

        Args:
            form: 本次新增或更新所使用的业务表单。

        Raises:
            BusinessError: 请填写八项评价、录用建议和详细意见、拒绝方向至少选择一项原因、录用方向不能选择拒绝原因。
        """
        # 1. 检查八项评价维度 + 录用建议 + 详细评审意见是否全部填写
        required = [
            'topic_conformity', 'topic_coverage', 'innovation', 'integrality',
            'literary_presentation', 'technical_depth', 'presentation_english',
            'overall_organization', 'recommendation', 'comments',
        ]
        if any(getattr(form, field) is None for field in required):
            raise BusinessError('INITIAL_REVIEW_INCOMPLETE', '请填写八项评价、录用建议和详细意见', 422)

        # 2. 校验录用/拒绝方向与三项拒绝原因勾选项不矛盾
        rejected = form.recommendation in {'weak_reject', 'reject', 'strong_reject'}
        reasons = form.reject_quality or form.reject_rewrite or form.reject_topic  # 三项拒绝理由至少勾选其一
        if rejected and not reasons:
            raise BusinessError('INITIAL_REVIEW_REASONS', '拒绝方向至少选择一项原因', 422)
        if not rejected and reasons:
            raise BusinessError('INITIAL_REVIEW_REASONS', '录用方向不能选择拒绝原因', 422)

    def read(self, task_id: int, user_id: int) -> tuple[InitialReviewResponse, str]:
        """读取审稿人本人的初审表；截止或撤稿后仍允许本人只读回看。

        Args:
            task_id: 目标审稿任务的编号。
            user_id: 目标用户账号的编号。

        Returns:
            二元组，依次为本次操作的业务结果及其编辑版本。
        """
        with self.database.transaction() as connection:
            context = self.repository.context(connection, task_id, user_id)  # 锁任务并校验当前用户是该任务审稿人
            now = self.database.now(connection)
            self.require_open(context, now)
            assert context is not None

            record = self.repository.find(connection, task_id)
            return self.response(context, record, now), self.etag(context, record)

    @staticmethod
    def require_open(context: InitialReviewContext | None, now: datetime) -> None:
        """未分配、未发布或尚未到评审开始时间的任务禁止读取和填写。

        Args:
            context: 操作所需的论文、会议和任务上下文。
            now: 判定业务窗口所使用的当前时间。

        Raises:
            BusinessError: 评审任务尚未开放或无权访问。
        """
        if context is None or context.task_published_at is None or now < context.task_published_at or now < context.starts_at:
            raise BusinessError('REVIEW_TASK_UNAVAILABLE', '评审任务尚未开放或无权访问', 404)

    def save(
        self,
        task_id: int,
        user_id: int,
        form: InitialReviewForm,
        expected_etag: str,
        submit: bool = False,
    ) -> tuple[InitialReviewResponse, str]:
        """审稿人在开放窗口内暂存或正式提交初审意见。

        submit 为 True 时要求表单完整并正式提交。已提交的记录在截止前可修改，暂存不会将其退回草稿。

        Args:
            task_id: 目标审稿任务的编号。
            user_id: 目标用户账号的编号。
            form: 本次新增或更新所使用的业务表单。
            expected_etag: 调用方上次读取记录时得到的编辑版本。
            submit: True 时正式提交并检查表单完整性，False 时暂存。

        Returns:
            二元组，依次为本次操作的业务结果及其编辑版本。

        Raises:
            BusinessError: 初审内容或期限已变化，请重新加载后再保存。
        """
        with self.database.transaction() as connection:
            # 1. 锁定任务并校验当前审稿人权限与开放时间窗口
            context = self.repository.context(connection, task_id, user_id)
            now = self.database.now(connection)
            self.require_open(context, now)
            assert context is not None

            # 2. 读取旧记录，检查是否已锁定编辑及 ETag 乐观锁版本
            record = self.repository.find(connection, task_id)
            state = self.response(context, record, now)
            if not state.can_edit:
                raise BusinessError('INITIAL_REVIEW_LOCKED', state.lock_reason or '初审已锁定', 409)
            if expected_etag != self.etag(context, record):
                raise BusinessError('INITIAL_REVIEW_CONFLICT', '初审内容或期限已变化，请重新加载后再保存', 409)

            # 3. 正式提交或修改已提交记录时，强制校验八维度表单完整性
            submitted_at = record.submitted_at if record else None
            if submit or submitted_at is not None:
                self.validate_complete(form)

            # 仅在首次正式提交时写入 submitted_at，后续截止前修改保留原首次提交时间
            if submit and submitted_at is None:
                submitted_at = now

            # 4. 落库并重新读取最新记录，返回最新状态与新 ETag
            self.repository.save(connection, task_id, form, submitted_at, now, record is not None)
            saved = self.repository.find(connection, task_id)
            return self.response(context, saved, now), self.etag(context, saved)
