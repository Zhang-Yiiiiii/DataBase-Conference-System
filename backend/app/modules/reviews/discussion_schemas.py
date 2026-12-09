"""定义作者回复与审稿讨论的请求和响应模型。"""

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.modules.reviews.initial_schemas import InitialReviewForm


class DiscussionPaper(BaseModel):
    """表示论文评审讨论所需的归属、公开状态和期限。

    Attributes:
        id: 记录的唯一编号。
        conference_id: 目标会议的编号。
        submitter_id: 登记提交该论文的作者账号编号。
        paper_number: 分配给论文并对用户展示的编号。
        email: 用户邮箱地址。
        starts_at: 本条记录对应活动或业务窗口的开始时间。
        due_at: 当前操作适用的截止时间。
        target_count: 该论文计划完成的评审数量。
        stopped: 任务或论文是否已停止参与后续评审。
    """
    id: int
    conference_id: int
    submitter_id: int
    paper_number: str
    email: str
    starts_at: datetime
    due_at: datetime
    target_count: int
    stopped: bool


class SharedReview(BaseModel):
    """表示对当前访问者公开的一份论文初审意见。

    Attributes:
        task_id: 目标审稿任务的编号。
        anonymous_code: 对作者展示的匿名审稿人代号。
        form: 本次新增或更新所使用的业务表单。
        submitted_at: 业务表单正式提交的时间。
        published_at: 内容或业务结果首次发布的时间。
    """
    task_id: str
    anonymous_code: str
    form: InitialReviewForm
    submitted_at: datetime
    published_at: datetime | None


class PaperReviews(BaseModel):
    """表示论文当前可查看的初审意见和收集进度。

    Attributes:
        paper_id: 目标论文的编号。
        paper_number: 分配给论文并对用户展示的编号。
        starts_at: 本条记录对应活动或业务窗口的开始时间。
        due_at: 当前操作适用的截止时间。
        received_count: 当前已收到且可按对应权限查看的意见数。
        expected_count: 论文按分配方案应收到的评审数量。
        items: 当前页的业务记录。
    """
    paper_id: str
    paper_number: str
    starts_at: datetime
    due_at: datetime
    received_count: int
    expected_count: int
    items: list[SharedReview]


class ReplyCreate(BaseModel):
    """表示作者或审稿人准备发表的讨论回复。

    Attributes:
        content: 用于存储或展示的当前内容。
    """
    model_config = ConfigDict(extra='forbid')
    content: str = Field(min_length=1, max_length=5000)

    @field_validator('content')
    @classmethod
    def clean_content(cls, value: str) -> str:
        """回复不能为空白，保留正文换行。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            经过本次处理得到的文本值。

        Raises:
            ValueError: 请填写回复内容。
        """
        value = value.strip()
        if not value:
            raise ValueError('请填写回复内容')
        return value


class ReplyItem(BaseModel):
    """表示评审讨论中的一条回复及发布者身份。

    Attributes:
        id: 记录的唯一编号。
        content: 用于存储或展示的当前内容。
        created_at: 该记录首次建立的时间。
        role: 回复作者在本条评审讨论中的业务身份。
    """
    id: str
    content: str
    created_at: datetime
    role: Literal['author', 'reviewer']


class DiscussionResponse(BaseModel):
    """表示一项评审讨论的分页回复及当前发言权限。

    Attributes:
        review: 对应任务的初审评价表和提交记录。
        due_at: 当前操作适用的截止时间。
        can_reply: 当前账号是否允许在讨论中发表回复。
        lock_reason: 当前业务操作受限的说明，空值表示可操作。
        items: 当前页的业务记录。
        total: 符合查询条件的记录总数。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
    """
    review: SharedReview
    due_at: datetime
    can_reply: bool
    lock_reason: str | None
    items: list[ReplyItem]
    total: int
    page: int
    page_size: int
