"""定义论文初审的请求和响应模型。"""

from datetime import datetime
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

ThreeOptions = Annotated[int, Field(strict=True, ge=1, le=3)]
FourOptions = Annotated[int, Field(strict=True, ge=1, le=4)]
Recommendation = Literal['strong_accept', 'accept', 'weak_accept', 'weak_reject', 'reject', 'strong_reject']


class InitialReviewForm(BaseModel):
    """暂存允许缺项，正式提交的完整性由服务层检查。

    Attributes:
        topic_conformity: 论文与会议主题的契合程度。
        topic_coverage: 论文对相关主题的覆盖程度。
        innovation: 论文方法或结论的创新性评价。
        integrality: 论文内容的完整性评价。
        literary_presentation: 论文表述的可读性评价。
        technical_depth: 论文工作的技术深度评价。
        presentation_english: 论文写作与英文表达评价。
        overall_organization: 论文整体结构组织评价。
        recommendation: 审稿人给出的接收或拒稿建议档次。
        comments: 审稿人填写的详细评语。
        reject_quality: 是否勾选质量或创新性不足。
        reject_rewrite: 是否建议论文大幅修改后重投。
        reject_topic: 是否勾选论文与会议主题不符。
    """
    model_config = ConfigDict(extra='forbid')
    topic_conformity: ThreeOptions | None = None
    topic_coverage: ThreeOptions | None = None
    innovation: FourOptions | None = None
    integrality: FourOptions | None = None
    literary_presentation: FourOptions | None = None
    technical_depth: FourOptions | None = None
    presentation_english: ThreeOptions | None = None
    overall_organization: ThreeOptions | None = None
    recommendation: Recommendation | None = None
    comments: str | None = Field(default=None, max_length=20000)
    reject_quality: bool = Field(default=False, strict=True)
    reject_rewrite: bool = Field(default=False, strict=True)
    reject_topic: bool = Field(default=False, strict=True)

    @field_validator('comments')
    @classmethod
    def clean_comments(cls, value: str | None) -> str | None:
        """去除首尾空白，空意见按未填写处理。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            满足条件的业务记录或处理结果，无法取得时返回 None。
        """
        return value.strip() or None if value is not None else None


class InitialReviewRecord(InitialReviewForm):
    """表示审稿任务已经保存的初审表和提交信息。

    Attributes:
        task_id: 目标审稿任务的编号。
        submitted_at: 业务表单正式提交的时间。
        published_at: 内容或业务结果首次发布的时间。
        updated_at: 该记录最近一次保存的时间。
    """
    task_id: int
    submitted_at: datetime | None
    published_at: datetime | None
    updated_at: datetime


class InitialReviewContext(BaseModel):
    """表示读取或保存初审时所需的任务和阶段状态。

    Attributes:
        task_id: 目标审稿任务的编号。
        conference_id: 目标会议的编号。
        paper_id: 目标论文的编号。
        reviewer_id: 负责评审的用户账号编号。
        task_published_at: 评审分配任务的发布时间。
        starts_at: 本条记录对应活动或业务窗口的开始时间。
        due_at: 当前操作适用的截止时间。
        stopped: 任务或论文是否已停止参与后续评审。
    """
    task_id: int
    conference_id: int
    paper_id: int
    reviewer_id: int
    task_published_at: datetime | None
    starts_at: datetime
    due_at: datetime
    stopped: bool


class InitialReviewResponse(BaseModel):
    """表示审稿人查看初审表时得到的状态和编辑权限。

    Attributes:
        task_id: 目标审稿任务的编号。
        form: 本次新增或更新所使用的业务表单。
        status: 记录所处的业务状态。
        submitted_at: 业务表单正式提交的时间。
        published_at: 内容或业务结果首次发布的时间。
        due_at: 当前操作适用的截止时间。
        can_edit: 当前账号是否可以修改相应资料。
        lock_reason: 当前业务操作受限的说明，空值表示可操作。
    """
    task_id: str
    form: InitialReviewForm
    status: Literal['not_started', 'draft', 'submitted']
    submitted_at: datetime | None
    published_at: datetime | None
    due_at: datetime
    can_edit: bool
    lock_reason: str | None
