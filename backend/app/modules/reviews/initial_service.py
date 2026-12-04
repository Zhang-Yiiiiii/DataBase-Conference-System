import hashlib
from datetime import datetime
from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.reviews.initial_repository import InitialReviewRepository
from app.modules.reviews.initial_schemas import InitialReviewContext, InitialReviewForm, InitialReviewRecord, InitialReviewResponse


class InitialReviewService:
    def __init__(self, database: Database, repository: InitialReviewRepository) -> None:
        self.database = database
        self.repository = repository

    @staticmethod
    def etag(context: InitialReviewContext, record: InitialReviewRecord | None) -> str:
        """版本包含任务时间和评审内容，未保存的空表单也有版本。"""
        content = context.model_dump_json() + (record.model_dump_json() if record else 'empty')
        return '"' + hashlib.sha256(content.encode()).hexdigest() + '"'

    @staticmethod
    def response(context: InitialReviewContext, record: InitialReviewRecord | None, now: datetime) -> InitialReviewResponse:
        """根据当前时间和已发布事实计算可编辑状态，不依赖后台扫描。"""
        reason = None
        if context.stopped:
            reason = '论文已撤稿或停止评审'
        elif record and record.published_at:
            reason = '初审意见已发布'
        elif now >= context.due_at:
            reason = '初审截止时间已到'
        form = InitialReviewForm.model_validate({field: getattr(record,field) for field in InitialReviewForm.model_fields}) if record else InitialReviewForm()
        return InitialReviewResponse(task_id=str(context.task_id),form=form,
            status='submitted' if record and record.submitted_at else 'draft' if record else 'not_started',
            submitted_at=record.submitted_at if record else None, published_at=record.published_at if record else None,
            due_at=context.due_at,can_edit=reason is None,lock_reason=reason)

    @staticmethod
    def validate_complete(form: InitialReviewForm) -> None:
        """检查正式初审的八项评价、建议、意见和拒绝原因。"""
        required = ['topic_conformity','topic_coverage','innovation','integrality','literary_presentation',
                    'technical_depth','presentation_english','overall_organization','recommendation','comments']
        if any(getattr(form,field) is None for field in required):
            raise BusinessError('INITIAL_REVIEW_INCOMPLETE','请填写八项评价、录用建议和详细意见',422)
        rejected = form.recommendation in {'weak_reject','reject','strong_reject'}
        reasons = form.reject_quality or form.reject_rewrite or form.reject_topic
        if rejected and not reasons:
            raise BusinessError('INITIAL_REVIEW_REASONS','拒绝方向至少选择一项原因',422)
        if not rejected and reasons:
            raise BusinessError('INITIAL_REVIEW_REASONS','录用方向不能选择拒绝原因',422)

    def read(self, task_id: int, user_id: int) -> tuple[InitialReviewResponse, str]:
        """读取本人的初审表；截止和撤稿后保留本人只读记录。"""
        with self.database.transaction() as connection:
            context = self.repository.context(connection,task_id,user_id)
            now = self.database.now(connection)
            self.require_open(context,now)
            assert context is not None
            record = self.repository.find(connection,task_id)
            return self.response(context,record,now),self.etag(context,record)

    @staticmethod
    def require_open(context: InitialReviewContext | None, now: datetime) -> None:
        """未分配、未发布或尚未开始的任务不能读取和填写初审。"""
        if context is None or context.task_published_at is None or now < context.task_published_at or now < context.starts_at:
            raise BusinessError('REVIEW_TASK_UNAVAILABLE','评审任务尚未开放或无权访问',404)

    def save(self, task_id: int, user_id: int, form: InitialReviewForm, expected_etag: str,
             submit: bool = False) -> tuple[InitialReviewResponse, str]:
        """在同一事务内校验归属、开放窗口、乐观锁版本并保存初审表。

        已提交记录允许在截止前修改，但仍须保持完整；暂存不会把已提交状态退回草稿。

        Args:
            task_id: 目标评审任务编号。
            user_id: 当前登录审稿人用户编号。
            form: 整份初审表单数据。
            expected_etag: 页面读取初审表时取得的乐观锁版本。
            submit: 为 True 表示正式提交；为 False 表示暂存或修改已提交内容。

        Returns:
            二元组 (response, etag)：
                - response: 保存后的初审表状态与内容。
                - etag: 最新初审内容与任务期限对应的乐观锁版本。

        Raises:
            BusinessError: 任务未开放或无权访问(404)、已锁定或版本冲突(409)、
                正式提交缺项或拒绝原因与建议矛盾(422)时抛出。
        """
        with self.database.transaction() as connection:
            context = self.repository.context(connection,task_id,user_id)
            now = self.database.now(connection)
            self.require_open(context,now)
            assert context is not None
            record = self.repository.find(connection,task_id)
            state = self.response(context,record,now)
            if not state.can_edit:
                raise BusinessError('INITIAL_REVIEW_LOCKED',state.lock_reason or '初审已锁定',409)
            if expected_etag != self.etag(context,record):
                raise BusinessError('INITIAL_REVIEW_CONFLICT','初审内容或期限已变化，请重新加载后再保存',409)
            submitted_at = record.submitted_at if record else None
            # 正式提交或修改已提交初审时，均强制校验八项评价、建议与拒绝原因一致性
            if submit or submitted_at is not None:
                self.validate_complete(form)
            # 仅在首次正式提交时写入 submitted_at，后续修改保留首次提交时间
            if submit and submitted_at is None:
                submitted_at = now
            self.repository.save(connection,task_id,form,submitted_at,now,record is not None)
            saved = self.repository.find(connection,task_id)
            return self.response(context,saved,now),self.etag(context,saved)
