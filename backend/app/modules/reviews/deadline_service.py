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
        """校验单任务补交及论文后续例外期限的合法性，保障回复≥48小时、复评≥24小时。

        Args:
            state: 锁内读取的论文当前期限与各任务状态。
            data: 本次提交的论文例外期限表单。
            effective: 合并会议默认时间与本次例外后的有效期限集合。
            now: 数据库当前时间。
            task_id: 设置单任务补交时传入任务编号，否则为 None。
            extension: 单任务补交的新初审截止时间，否则为 None。

        Raises:
            BusinessError: 论文已停止/结果已发布/任务不可补交(409)，
                或新截止不在未来、时间间隔不足(422)时抛出。
        """
        if state.stopped:
            raise BusinessError('DEADLINES_LOCKED','论文已停止评审，不能修改期限',409)
        if state.decision_published_at is not None:
            # 录用结果发布后冻结全部评审阶段期限，仅允许延长定稿截止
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
        # 校验最小缓冲窗口：回复 >= 48h，复评 >= 24h，且结果发布 <= 定稿截止
        if effective.rebuttal_due_at-max(anchors)<MIN_REPLY_TIME:
            raise BusinessError('INVALID_DEADLINES','回复截止须至少晚于补交截止或意见开放时间48小时',422)
        if effective.reassessment_due_at-effective.rebuttal_due_at<MIN_REASSESSMENT_TIME:
            raise BusinessError('INVALID_DEADLINES','复评截止须至少晚于回复截止24小时',422)
        if effective.decision_publish_at<effective.reassessment_due_at or effective.final_due_at<=effective.decision_publish_at:
            raise BusinessError('INVALID_DEADLINES','结果发布时间不得早于复评截止，定稿截止必须晚于结果发布',422)

    def save(self, conference_id: int, user_id: int, data: PaperDeadlineUpdate, expected_etag: str,
             paper_id: int | None = None, task_id: int | None = None) -> tuple[PaperDeadlineResponse,str]:
        """在同一事务内校验权限、乐观锁版本与时间链条后，保存任务补交或论文例外期限。

        Args:
            conference_id: 目标会议编号。
            user_id: 当前操作的会议管理员用户编号。
            data: 例外期限或补交表单。
            expected_etag: 页面加载时取得的乐观锁版本。
            paper_id: 单篇例外配置时传入论文编号；补交时可为 None（由 task_id 反查）。
            task_id: 单任务补交时传入评审任务编号。

        Returns:
            二元组 (response, etag)：保存后的最新期限配置与新版本号。

        Raises:
            BusinessError: 论文或任务不存在(404)、版本冲突或已锁定(409)、时间不合法(422)时抛出。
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
            # 例外字段为空时自动回退采用会议默认期限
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
