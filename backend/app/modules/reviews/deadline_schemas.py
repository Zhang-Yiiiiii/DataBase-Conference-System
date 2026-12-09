"""定义论文例外期限与审稿补交的请求和响应模型。"""

from datetime import datetime
from typing import Annotated
from pydantic import AwareDatetime, BaseModel, ConfigDict

ZonedTime = Annotated[datetime, AwareDatetime]


class PaperDeadlineUpdate(BaseModel):
    """完整提交四项例外值，空值表示沿用会议默认时间。

    Attributes:
        special_rebuttal_due_at: 该论文单独设置的回复截止时间。
        special_reassessment_due_at: 该论文单独设置的复评截止时间。
        special_decision_publish_at: 该论文单独设置的结果发布时间。
        special_final_due_at: 该论文单独设置的定稿截止时间。
    """
    model_config = ConfigDict(extra='forbid')
    special_rebuttal_due_at: ZonedTime | None = None
    special_reassessment_due_at: ZonedTime | None = None
    special_decision_publish_at: ZonedTime | None = None
    special_final_due_at: ZonedTime | None = None


class ReviewExtensionUpdate(PaperDeadlineUpdate):
    """表示对单项审稿任务设置补交的期限配置。

    Attributes:
        initial_review_due_at: 提交或修改正式初审的默认截止时间。
    """
    initial_review_due_at: ZonedTime


class EffectiveDeadlines(BaseModel):
    """表示应用默认配置和单篇例外后实际生效的期限。

    Attributes:
        rebuttal_due_at: 论文评审讨论的默认截止时间。
        reassessment_due_at: 审稿人提交复评意见的默认截止时间。
        decision_publish_at: 录用决定向作者发布的默认时间。
        final_due_at: 作者提交定稿的默认截止时间。
    """
    rebuttal_due_at: datetime
    reassessment_due_at: datetime
    decision_publish_at: datetime
    final_due_at: datetime


class DeadlineTask(BaseModel):
    """表示论文中一项审稿任务的有效截止与提交状态。

    Attributes:
        id: 记录的唯一编号。
        anonymous_code: 对作者展示的匿名审稿人代号。
        reviewer_name: 审稿人的显示姓名。
        initial_review_due_at: 提交或修改正式初审的默认截止时间。
        effective_due_at: 综合默认和单篇例外配置后实际适用的截止时间。
        published_at: 内容或业务结果首次发布的时间。
        submitted_at: 业务表单正式提交的时间。
        review_published_at: 初审意见向论文作者开放的实际时间。
    """
    id: str
    anonymous_code: str
    reviewer_name: str | None
    initial_review_due_at: datetime | None
    effective_due_at: datetime
    published_at: datetime | None
    submitted_at: datetime | None
    review_published_at: datetime | None


class PaperDeadlineState(BaseModel):
    """表示管理员查询到的论文期限和任务状态。

    Attributes:
        paper_id: 目标论文的编号。
        conference_id: 目标会议的编号。
        paper_number: 分配给论文并对用户展示的编号。
        stopped: 任务或论文是否已停止参与后续评审。
        decision_published_at: 录用决定实际上向作者公开的时间。
        review_starts_at: 已发布审稿任务向审稿人开放的时间。
        initial_review_due_at: 提交或修改正式初审的默认截止时间。
        rebuttal_starts_at: 作者回复与审稿人讨论的开始时间。
        defaults: 会议为各阶段设置的默认期限。
        overrides: 为单篇论文填写的例外期限。
        effective: 应用默认值和例外配置后实际生效的评审期限。
        tasks: 本次操作涉及的审稿任务记录。
    """
    paper_id: str
    conference_id: str
    paper_number: str
    stopped: bool
    decision_published_at: datetime | None
    review_starts_at: datetime
    initial_review_due_at: datetime
    rebuttal_starts_at: datetime
    defaults: EffectiveDeadlines
    overrides: PaperDeadlineUpdate
    effective: EffectiveDeadlines
    tasks: list[DeadlineTask]


class PaperDeadlineResponse(PaperDeadlineState):
    """表示论文例外期限的详情及当前可修改范围。

    Attributes:
        can_edit_review: 管理员是否还能调整论文评审期限。
        can_edit_final: 管理员是否还能调整论文的定稿截止时间。
    """
    can_edit_review: bool
    can_edit_final: bool
