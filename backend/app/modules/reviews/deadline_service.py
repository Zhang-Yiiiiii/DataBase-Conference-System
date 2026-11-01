import hashlib
from datetime import datetime
from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.reviews.deadline_repository import PaperDeadlineRepository,DEADLINE_FIELDS
from app.modules.reviews.deadline_schemas import PaperDeadlineState,PaperDeadlineUpdate,ReviewExtensionUpdate,EffectiveDeadlines,PaperDeadlineResponse

from app.modules.reviews.deadline_rules import MIN_REPLY_TIME,MIN_REASSESSMENT_TIME


class PaperDeadlineService:
    def __init__(self, database: Database, repository: PaperDeadlineRepository) -> None:
        self.database=database
        self.repository=repository

    @staticmethod
    def etag(state: PaperDeadlineState) -> str:
        """把会议默认时间、例外值和提交状态一起纳入版本检查。"""
        return '"'+hashlib.sha256(state.model_dump_json().encode()).hexdigest()+'"'

    @staticmethod
    def response(state: PaperDeadlineState) -> PaperDeadlineResponse:
        """结果发布后锁定评审期限，仍允许单独延长定稿期限。"""
        return PaperDeadlineResponse(**state.model_dump(),can_edit_review=not state.stopped and state.decision_published_at is None,
                                     can_edit_final=not state.stopped)

    @staticmethod
    def require_state(state: PaperDeadlineState | None) -> PaperDeadlineState:
        """隐藏无权访问的会议和论文。"""
        if state is None:
            raise BusinessError('PAPER_NOT_FOUND','论文不存在或无本会议管理权限',404)
        return state

    def read(self, conference_id: int, paper_id: int, user_id: int) -> tuple[PaperDeadlineResponse,str]:
        """返回管理员时间配置和版本，页面可以预览空值所采用的会议默认时间。"""
        with self.database.transaction() as connection:
            state=self.require_state(self.repository.load(connection,conference_id,paper_id,user_id))
            return self.response(state),self.etag(state)

    @staticmethod
    def validate(state: PaperDeadlineState, data: PaperDeadlineUpdate, effective: EffectiveDeadlines,
                 now: datetime, task_id: int | None, extension: datetime | None) -> None:
        """校验补交和整条时间顺序，避免单独延期后挤掉作者回复、复评的时间。

        未修改的历史时间可保留；发生改变的有效截止必须在未来。
        """
        if state.stopped:
            raise BusinessError('DEADLINES_LOCKED','论文已停止评审，不能修改期限',409)
        if state.decision_published_at is not None:
            changed=any(getattr(data,f'special_{field}')!=getattr(state.overrides,f'special_{field}') for field in DEADLINE_FIELDS[:-1])
            if task_id is not None or changed:
                raise BusinessError('DEADLINES_LOCKED','录用结果已发布，本轮评审期限已锁定',409)
            if effective.final_due_at<state.effective.final_due_at:
                raise BusinessError('INVALID_DEADLINES','结果发布后定稿截止只能延长',422)
        for field in DEADLINE_FIELDS:
            if getattr(effective,field)!=getattr(state.effective,field) and getattr(effective,field)<=now:
                raise BusinessError('INVALID_DEADLINES','调整后的有效截止时间必须晚于当前时间',422)
        task=next((item for item in state.tasks if item.id==str(task_id)),None)
        if task_id is not None:
            if task is None or task.published_at is None or now<state.review_starts_at:
                raise BusinessError('EXTENSION_UNAVAILABLE','只能为已开放的原评审任务设置补交',409)
            if task.submitted_at is not None:
                raise BusinessError('EXTENSION_UNAVAILABLE','该初审已正式提交，不能设置补交期限',409)
            if extension is None or extension<=now or extension<=task.effective_due_at:
                raise BusinessError('INVALID_EXTENSION','补交截止必须晚于当前时间和原有效截止',422)
        # 汇总所有未提交任务的期限，不能因给其中一个任务延期而忽略另一个任务。
        anchors=[state.rebuttal_starts_at]
        for item in state.tasks:
            if item.published_at is None:
                continue
            if item.submitted_at is None:
                anchors.append(extension if item.id==str(task_id) and extension is not None else item.effective_due_at)
            elif item.review_published_at is not None:
                anchors.append(item.review_published_at)
            elif task_id is not None or effective.rebuttal_due_at!=state.effective.rebuttal_due_at:
                anchors.append(now)
        if effective.rebuttal_due_at-max(anchors)<MIN_REPLY_TIME:
            raise BusinessError('INVALID_DEADLINES','回复截止须至少晚于补交截止或意见开放时间48小时',422)
        if effective.reassessment_due_at-effective.rebuttal_due_at<MIN_REASSESSMENT_TIME:
            raise BusinessError('INVALID_DEADLINES','复评截止须至少晚于回复截止24小时',422)
        if effective.decision_publish_at<effective.reassessment_due_at or effective.final_due_at<=effective.decision_publish_at:
            raise BusinessError('INVALID_DEADLINES','结果发布时间不得早于复评截止，定稿截止必须晚于结果发布',422)

    def save(self, conference_id: int, user_id: int, data: PaperDeadlineUpdate, expected_etag: str,
             paper_id: int | None = None, task_id: int | None = None) -> tuple[PaperDeadlineResponse,str]:
        """检查最新权限、状态、版本后，在同一事务中保存任务补交和论文后续期限。

        paper_id用于单篇配置；task_id用于补交，论文编号由数据库任务关系取得。
        """
        with self.database.transaction() as connection:
            if task_id is not None:
                paper_id=self.repository.task_paper(connection,conference_id,task_id)
            if paper_id is None:
                raise BusinessError('PAPER_NOT_FOUND','论文或任务不存在',404)
            state=self.require_state(self.repository.load(connection,conference_id,paper_id,user_id))
            if expected_etag!=self.etag(state):
                raise BusinessError('DEADLINES_CONFLICT','期限或评审状态已变化，请重新加载',409)
            overrides=PaperDeadlineUpdate.model_validate({field:getattr(data,field) for field in PaperDeadlineUpdate.model_fields})
            effective=EffectiveDeadlines.model_validate({field:getattr(overrides,f'special_{field}') or getattr(state.defaults,field) for field in DEADLINE_FIELDS})
            extension=data.initial_review_due_at if isinstance(data,ReviewExtensionUpdate) else None
            now=self.database.now(connection)
            self.validate(state,overrides,effective,now,task_id,extension)
            if task_id is not None and extension is not None:
                self.repository.save_extension(connection,task_id,extension)
            if overrides!=state.overrides:
                self.repository.save_paper(connection,paper_id,overrides)
            saved=self.require_state(self.repository.load(connection,conference_id,paper_id,user_id))
            return self.response(saved),self.etag(saved)
