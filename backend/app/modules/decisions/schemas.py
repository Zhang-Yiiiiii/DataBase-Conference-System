"""提供录用决定的请求和响应模型。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.reviews.discussion_schemas import DiscussionPaper
from app.modules.reviews.reassessment import ReassessmentForm


class DecisionForm(BaseModel):
    """管理员确认或修改录用决定的请求表单。

    Attributes:
        decision: 针对论文给出的录用或拒稿决定。
        reason: 产生当前业务状态或执行操作的具体原因。
        acknowledge_missing: 管理员是否确认在有复评缺失时仍作出决定。
    """

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    decision: Literal['accept', 'reject']
    reason: str = Field(min_length=1, max_length=10000)
    # 存在缺失复评时，管理员必须显式勾选确认已知晓才能提交决定
    acknowledge_missing: bool = Field(default=False, strict=True)


class ExitForm(BaseModel):
    """管理员办理录用后退出的请求表单。

    Attributes:
        reason: 产生当前业务状态或执行操作的具体原因。
    """

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=500)


class DecisionRecord(BaseModel):
    """数据库 paper_decisions 表中的录用决定记录。

    Attributes:
        decision: 针对论文给出的录用或拒稿决定。
        reason: 产生当前业务状态或执行操作的具体原因。
        confirmed_at: 管理员确认录用或拒稿决定的时间。
        published_at: 内容或业务结果首次发布的时间。
        updated_at: 该记录最近一次保存的时间。
    """

    decision: Literal['accept', 'reject']
    reason: str
    confirmed_at: datetime
    published_at: datetime | None
    updated_at: datetime


class ReviewSummary(BaseModel):
    """单条评审任务的初审与复评完成汇总（供管理员决策参考）。

    Attributes:
        task_id: 目标审稿任务的编号。
        anonymous_code: 对作者展示的匿名审稿人代号。
        initial_submitted: 对应审稿任务是否已提交正式初审意见。
        reassessment: 审稿人复核初审意见后给出的最终建议。
        updated_at: 该记录最近一次保存的时间。
    """

    task_id: str
    anonymous_code: str
    initial_submitted: bool
    reassessment: ReassessmentForm | None
    updated_at: datetime | None


class DecisionContext(BaseModel):
    """内部业务上下文：汇总论文、有效期限、已有决定与全部评审进度。

    Attributes:
        paper: 本次处理的论文及其业务状态。
        eligibility: 当前送审资格判定结果。
        reassessment_due_at: 审稿人提交复评意见的默认截止时间。
        decision_publish_at: 录用决定向作者发布的默认时间。
        final_due_at: 作者提交定稿的默认截止时间。
        exited_at: 已录用论文办理退出会议的时间。
        exit_reason: 办理录用后退出时登记的原因。
        record: 当前关联的业务记录，空值表示尚未建立。
        reviews: 论文当前可见的评审意见或管理员评审依据。
    """

    paper: DiscussionPaper
    eligibility: str
    reassessment_due_at: datetime
    decision_publish_at: datetime
    final_due_at: datetime
    exited_at: datetime | None
    exit_reason: str | None
    record: DecisionRecord | None
    reviews: list[ReviewSummary]


class DecisionResponse(BaseModel):
    """管理端录用决定页面返回数据（包含统计计数与按钮可用状态）。

    Attributes:
        paper_id: 目标论文的编号。
        paper_number: 分配给论文并对用户展示的编号。
        decision: 针对论文给出的录用或拒稿决定。
        reassessment_due_at: 审稿人提交复评意见的默认截止时间。
        decision_publish_at: 录用决定向作者发布的默认时间。
        final_due_at: 作者提交定稿的默认截止时间。
        expected_count: 论文按分配方案应收到的评审数量。
        completed_count: 已经按要求提交的评审记录数量。
        missing_count: 尚未收到的应交评审记录数量。
        reviews: 论文当前可见的评审意见或管理员评审依据。
        can_confirm: 当前操作者是否可确认录用决定。
        can_exit: 当前操作者是否可办理录用后退出。
        lock_reason: 当前业务操作受限的说明，空值表示可操作。
        exited_at: 已录用论文办理退出会议的时间。
        exit_reason: 办理录用后退出时登记的原因。
    """

    paper_id: str
    paper_number: str
    decision: DecisionRecord | None
    reassessment_due_at: datetime
    decision_publish_at: datetime
    final_due_at: datetime
    expected_count: int
    completed_count: int
    missing_count: int
    reviews: list[ReviewSummary]
    can_confirm: bool
    can_exit: bool
    lock_reason: str | None
    exited_at: datetime | None
    exit_reason: str | None


class AuthorDecision(BaseModel):
    """作者端查看已发布录用结果的返回数据。

    Attributes:
        paper_id: 目标论文的编号。
        decision: 针对论文给出的录用或拒稿决定。
        final_due_at: 作者提交定稿的默认截止时间。
        exited_at: 已录用论文办理退出会议的时间。
        exit_reason: 办理录用后退出时登记的原因。
    """

    paper_id: str
    decision: DecisionRecord
    final_due_at: datetime
    exited_at: datetime | None
    exit_reason: str | None
