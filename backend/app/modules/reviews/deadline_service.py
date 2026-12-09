"""定义论文例外期限与审稿补交的业务操作。"""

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
    """处理论文评审的业务操作。

    Attributes:
        database: 提供应用数据库连接和事务的对象。
        repository: 负责当前模块与数据库读写的业务仓储。
    """
    def __init__(self, database: Database, repository: PaperDeadlineRepository) -> None:
        """初始化处理本模块业务所需的依赖和配置。

        Args:
            database: 提供应用数据库连接和事务的对象。
            repository: 负责当前模块与数据库读写的业务仓储。
        """
        self.database = database
        self.repository = repository

    @staticmethod
    def etag(state: PaperDeadlineState) -> str:
        """生成覆盖会议默认和论文例外期限的编辑版本。

        Args:
            state: 用于本次判断的业务状态和关联资料。

        Returns:
            根据当前业务状态生成的编辑版本。
        """
        return '"' + hashlib.sha256(state.model_dump_json().encode()).hexdigest() + '"'

    @staticmethod
    def response(state: PaperDeadlineState) -> PaperDeadlineResponse:
        """汇总论文期限及会议管理员目前可调整的项目。

        Args:
            state: 用于本次判断的业务状态和关联资料。

        Returns:
            论文阶段期限、各任务补交期限及管理员可编辑的范围。
        """
        return PaperDeadlineResponse(
            **state.model_dump(),
            can_edit_review=not state.stopped and state.decision_published_at is None,  # 录用发布前可调评审期
            can_edit_final=not state.stopped,  # 未停止评审均可延长定稿截止
        )

    @staticmethod
    def require_state(state: PaperDeadlineState | None) -> PaperDeadlineState:
        """隐藏无权访问或不存在的会议/论文，统一返回 404。

        Args:
            state: 用于本次判断的业务状态和关联资料。

        Returns:
            已确认可由当前管理员访问的论文期限快照。

        Raises:
            BusinessError: 论文不存在或无本会议管理权限。
        """
        if state is None:
            raise BusinessError('PAPER_NOT_FOUND', '论文不存在或无本会议管理权限', 404)
        return state

    def read(self, conference_id: int, paper_id: int, user_id: int) -> tuple[PaperDeadlineResponse, str]:
        """读取单篇论文的默认期限、例外覆盖值及各评审任务状态。

        Args:
            conference_id: 目标会议的编号。
            paper_id: 目标论文的编号。
            user_id: 目标用户账号的编号。

        Returns:
            二元组，依次为本次操作的业务结果及其编辑版本。
        """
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
        """校验单篇论文例外期限与评审任务补交的时间顺序。

        作者回复至少 48 小时，审稿人复评至少 24 小时。

        Args:
            state: 用于本次判断的业务状态和关联资料。
            data: 此次请求中待校验并处理的业务表单。
            effective: 应用默认值和例外配置后实际生效的评审期限。
            now: 判定业务窗口所使用的当前时间。
            task_id: 目标审稿任务的编号。
            extension: 为单项审稿任务设置的补交截止时间。

        Raises:
            BusinessError: 论文已停止评审，不能修改期限、录用结果已发布，本轮评审期限已锁定、结果发布后定稿截止只能延长。
        """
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
        """会议管理员保存论文例外期限或审稿任务补交期限。

        传入 paper_id 时调整论文后续期限，传入 task_id 时还需设置该任务的补交截止时间。

        Args:
            conference_id: 目标会议的编号。
            user_id: 目标用户账号的编号。
            data: 此次请求中待校验并处理的业务表单。
            expected_etag: 调用方上次读取记录时得到的编辑版本。
            paper_id: 目标论文的编号。
            task_id: 传入时设置此项任务的补交截止以及所属论文的例外期限。

        Returns:
            二元组，依次为本次操作的业务结果及其编辑版本。

        Raises:
            BusinessError: 论文或任务不存在、期限或评审状态已变化，请重新加载。
        """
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
