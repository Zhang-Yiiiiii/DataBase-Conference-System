import hashlib
from datetime import datetime

from app.core.database import Database
from app.core.errors import BusinessError
from app.modules.reviews.deadline_repository import DEADLINE_FIELDS, PaperDeadlineRepository
from app.modules.reviews.deadline_rules import MIN_REASSESSMENT_TIME, MIN_REPLY_TIME
from app.modules.reviews.deadline_schemas import (
    EffectiveDeadlines,
    PaperDeadlineResponse,
    PaperDeadlineState,
    PaperDeadlineUpdate,
    ReviewExtensionUpdate,
)


class PaperDeadlineService:
    def __init__(self, database: Database, repository: PaperDeadlineRepository) -> None:
        self.database = database
        self.repository = repository

    @staticmethod
    def etag(state: PaperDeadlineState) -> str:
        """把会议默认时间、例外覆盖值与各任务提交状态共同纳入 SHA-256 版本检查。"""
        return '"' + hashlib.sha256(state.model_dump_json().encode()).hexdigest() + '"'

    @staticmethod
    def response(state: PaperDeadlineState) -> PaperDeadlineResponse:
        """计算前端权限标志：结果发布后锁定评审期限，但仍允许单独延长定稿截止。"""
        return PaperDeadlineResponse(
            **state.model_dump(),
            can_edit_review=not state.stopped and state.decision_published_at is None,  # 录用发布前可调评审期
            can_edit_final=not state.stopped,  # 未停止评审均可延长定稿截止
        )

    @staticmethod
    def require_state(state: PaperDeadlineState | None) -> PaperDeadlineState:
        """隐藏无权访问或不存在的会议/论文，统一返回 404。"""
        if state is None:
            raise BusinessError('PAPER_NOT_FOUND', '论文不存在或无本会议管理权限', 404)
        return state

    def read(self, conference_id: int, paper_id: int, user_id: int) -> tuple[PaperDeadlineResponse, str]:
        """读取单篇论文的默认期限、例外覆盖值及各评审任务状态。"""
        with self.database.transaction() as connection:
            state = self.require_state(self.repository.load(connection, conference_id, paper_id, user_id))
            return self.response(state), self.etag(state)

    @staticmethod
    def validate(
        state: PaperDeadlineState,
        data: PaperDeadlineUpdate,
        effective: EffectiveDeadlines,
        now: datetime,
        task_id: int | None,
        extension: datetime | None,
    ) -> None:
        """校验单任务补交及论文后续例外期限的合法性，保障回复≥48小时、复评≥24小时。"""
        # 1. 检查论文是否已停止评审；若录用结果已发布，则冻结评审期仅允许延长定稿截止
        if state.stopped:
            raise BusinessError('DEADLINES_LOCKED', '论文已停止评审，不能修改期限', 409)

        if state.decision_published_at is not None:
            changed = any(
                getattr(data, f'special_{field}') != getattr(state.overrides, f'special_{field}')
                for field in DEADLINE_FIELDS[:-1]  # 最后一个字段是 final_due_at，前面全是评审期字段
            )
            if task_id is not None or changed:
                raise BusinessError('DEADLINES_LOCKED', '录用结果已发布，本轮评审期限已锁定', 409)
            if effective.final_due_at < state.effective.final_due_at:
                raise BusinessError('INVALID_DEADLINES', '结果发布后定稿截止只能延长', 422)

        # 2. 任何被修改过的有效截止时间都必须晚于当前时刻
        for field in DEADLINE_FIELDS:
            if getattr(effective, field) != getattr(state.effective, field) and getattr(effective, field) <= now:
                raise BusinessError('INVALID_DEADLINES', '调整后的有效截止时间必须晚于当前时间', 422)

        # 3. 若本次是给某个审稿任务设补交期限，校验该任务已开放、未提交且新期限更晚
        task = next((item for item in state.tasks if item.id == str(task_id)), None)
        if task_id is not None:
            if task is None or task.published_at is None or now < state.review_starts_at:
                raise BusinessError('EXTENSION_UNAVAILABLE', '只能为已开放的原评审任务设置补交', 409)
            if task.submitted_at is not None:
                raise BusinessError('EXTENSION_UNAVAILABLE', '该初审已正式提交，不能设置补交期限', 409)
            if extension is None or extension <= now or extension <= task.effective_due_at:
                raise BusinessError('INVALID_EXTENSION', '补交截止必须晚于当前时间和原有效截止', 422)

        # 4. 收集所有会影响回复起算点的锚点时间（未交任务取其截止时间，已发布取发布时间）
        anchors = [state.rebuttal_starts_at]
        for item in state.tasks:
            if item.published_at is None:
                continue
            if item.submitted_at is None:
                anchors.append(extension if item.id == str(task_id) and extension is not None else item.effective_due_at)
            elif item.review_published_at is not None:
                anchors.append(item.review_published_at)
            elif task_id is not None or effective.rebuttal_due_at != state.effective.rebuttal_due_at:
                anchors.append(now)  # 已交但尚未发布的意见，最早从此刻开放给作者

        # 5. 校验最小缓冲间隔：回复 >= 48 小时，复评 >= 24 小时，且结果发布 <= 定稿截止
        if effective.rebuttal_due_at - max(anchors) < MIN_REPLY_TIME:
            raise BusinessError('INVALID_DEADLINES', '回复截止须至少晚于补交截止或意见开放时间48小时', 422)
        if effective.reassessment_due_at - effective.rebuttal_due_at < MIN_REASSESSMENT_TIME:
            raise BusinessError('INVALID_DEADLINES', '复评截止须至少晚于回复截止24小时', 422)
        if effective.decision_publish_at < effective.reassessment_due_at or effective.final_due_at <= effective.decision_publish_at:
            raise BusinessError('INVALID_DEADLINES', '结果发布时间不得早于复评截止，定稿截止必须晚于结果发布', 422)

    def save(
        self,
        conference_id: int,
        user_id: int,
        data: PaperDeadlineUpdate,
        expected_etag: str,
        paper_id: int | None = None,
        task_id: int | None = None,
    ) -> tuple[PaperDeadlineResponse, str]:
        """在同一事务内校验权限、乐观锁版本与时间链条后，保存任务补交或论文例外期限。"""
        with self.database.transaction() as connection:
            # 1. 若按任务补交进入，先通过 task_id 反查所属 paper_id
            if task_id is not None:
                paper_id = self.repository.task_paper(connection, conference_id, task_id)
            if paper_id is None:
                raise BusinessError('PAPER_NOT_FOUND', '论文或任务不存在', 404)

            # 2. 锁定会议与论文并核对乐观锁 ETag
            state = self.require_state(self.repository.load(connection, conference_id, paper_id, user_id))
            if expected_etag != self.etag(state):
                raise BusinessError('DEADLINES_CONFLICT', '期限或评审状态已变化，请重新加载', 409)

            # 3. 计算合并后的有效期限（例外值为空时自动回退采用会议默认期限）
            overrides = PaperDeadlineUpdate.model_validate({field: getattr(data, field) for field in PaperDeadlineUpdate.model_fields})
            effective = EffectiveDeadlines.model_validate(
                {field: getattr(overrides, f'special_{field}') or getattr(state.defaults, field) for field in DEADLINE_FIELDS}
            )
            extension = data.initial_review_due_at if isinstance(data, ReviewExtensionUpdate) else None
            now = self.database.now(connection)

            # 4. 执行完整时间链条与缓冲窗口校验，通过后写入任务补交与论文例外字段
            self.validate(state, overrides, effective, now, task_id, extension)

            if task_id is not None and extension is not None:
                self.repository.save_extension(connection, task_id, extension)
            if overrides != state.overrides:
                self.repository.save_paper(connection, paper_id, overrides)

            # 5. 重新加载最新状态并生成新版本 ETag
            saved = self.require_state(self.repository.load(connection, conference_id, paper_id, user_id))
            return self.response(saved), self.etag(saved)
