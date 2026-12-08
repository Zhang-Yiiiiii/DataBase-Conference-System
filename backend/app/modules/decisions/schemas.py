from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.reviews.discussion_schemas import DiscussionPaper
from app.modules.reviews.reassessment import ReassessmentForm


class DecisionForm(BaseModel):
    """管理员确认或修改录用决定的请求表单。"""

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    decision: Literal['accept', 'reject']
    reason: str = Field(min_length=1, max_length=10000)
    # 存在缺失复评时，管理员必须显式勾选确认已知晓才能提交决定
    acknowledge_missing: bool = Field(default=False, strict=True)


class ExitForm(BaseModel):
    """管理员办理录用后退出的请求表单。"""

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=500)


class DecisionRecord(BaseModel):
    """数据库 paper_decisions 表中的录用决定记录。"""

    decision: Literal['accept', 'reject']
    reason: str
    confirmed_at: datetime
    published_at: datetime | None
    updated_at: datetime


class ReviewSummary(BaseModel):
    """单条评审任务的初审与复评完成汇总（供管理员决策参考）。"""

    task_id: str
    anonymous_code: str
    initial_submitted: bool
    reassessment: ReassessmentForm | None
    updated_at: datetime | None


class DecisionContext(BaseModel):
    """内部业务上下文：汇总论文、有效期限、已有决定与全部评审进度。"""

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
    """管理端录用决定页面返回数据（包含统计计数与按钮可用状态）。"""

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
    """作者端查看已发布录用结果的返回数据。"""

    paper_id: str
    decision: DecisionRecord
    final_due_at: datetime
    exited_at: datetime | None
    exit_reason: str | None
