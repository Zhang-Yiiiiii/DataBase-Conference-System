"""提供会议管理的请求和响应模型。"""

from datetime import datetime
from typing import Annotated
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator
from app.core.constants import MAX_BIGINT


# 会议公开前应填写的基本内容，发布后编辑也沿用这组要求
REQUIRED_CONFERENCE_CONTENT = (
    ("introduction", "会议介绍"), ("call_for_papers", "征文说明"),
    ("writing_requirements", "论文写作要求"), ("venue", "会议地点"),
)


class ConferenceCreate(BaseModel):
    """创建会议的输入，管理员编号来自平台端选择的已有用户。

    Attributes:
        name: 展示在页面上的名称。
        admin_user_ids: 创建会议时指定的管理员账号编号。
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    admin_user_ids: list[int] = Field(min_length=1)

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: object) -> object:
        """去除会议名称首尾空白，再由字段规则检查长度。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            本次会议管理操作取得的 object 结果。
        """
        return value.strip() if isinstance(value, str) else value

    @field_validator("admin_user_ids", mode="before")
    @classmethod
    def check_admin_ids(cls, value: object) -> object:
        """检查管理员编号，并将前端传来的十进制字符串转换为整数。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            规范化后的管理员账号编号列表，供后续字段校验使用。

        Raises:
            ValueError: 请选择会议管理员、管理员编号格式不正确、不能重复选择同一位管理员。
        """
        if not isinstance(value, list):
            raise ValueError("请选择会议管理员")
        result: list[int] = []
        for item in value:
            if isinstance(item, str) and item.isascii() and item.isdecimal() and len(item) <= 19:
                item = int(item)
            if type(item) is not int or not 1 <= item <= MAX_BIGINT:
                raise ValueError("管理员编号格式不正确")
            result.append(item)
        if len(result) != len(set(result)):
            raise ValueError("不能重复选择同一位管理员")
        return result


class ConferenceResponse(BaseModel):
    """表示创建会议后返回的会议资料与管理员信息。

    Attributes:
        id: 记录的唯一编号。
    """
    id: str


class ConferenceListItem(BaseModel):
    """会议列表中展示的编号、名称和发布状态。

    Attributes:
        id: 记录的唯一编号。
        name: 展示在页面上的名称。
        is_published: 该条内容是否已对外发布。
    """

    id: str
    name: str
    is_published: bool


class ConferenceListResponse(BaseModel):
    """表示会议查询的当前页资料及匹配结果总数。

    Attributes:
        items: 当前页的业务记录。
        total: 符合查询条件的记录总数。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
    """

    items: list[ConferenceListItem]
    total: int
    page: int
    page_size: int


class ConferenceUpdate(BaseModel):
    """表示管理员可修改的会议介绍、征文和会务资料。

    Attributes:
        name: 展示在页面上的名称。
        introduction: 门户展示的会议介绍。
        call_for_papers: 会议征文主题和投稿说明。
        writing_requirements: 会议对稿件格式和内容的要求。
        venue: 会议举办地点。
        accommodation_info: 参会者需要了解的住宿安排。
        transport_info: 参会者需要了解的交通安排。
    """

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    introduction: str | None = None
    call_for_papers: str | None = None
    writing_requirements: str | None = None
    venue: str | None = None
    accommodation_info: str | None = None
    transport_info: str | None = None

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: object) -> object:
        """整理会议名称并检查其是否符合字段长度限制。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            本次会议管理操作取得的 object 结果。
        """
        return value.strip() if isinstance(value, str) else value

    @field_validator("introduction", "call_for_papers", "writing_requirements", "venue",
                     "accommodation_info", "transport_info", mode="before")
    @classmethod
    def clean_optional_text(cls, value: object) -> object:
        """整理可选会议资料，将纯空白内容视为未填写。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            本次会议管理操作取得的 object 结果。
        """
        return value.strip() or None if isinstance(value, str) else value

    @field_validator("venue")
    @classmethod
    def check_venue_length(cls, value: str | None) -> str | None:
        """校验会议地点是否符合数据库字段长度限制。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            通过检查的会议地点。未填写时返回 None。

        Raises:
            ValueError: 会议地点过长。
        """
        if value is not None and len(value.encode("utf-8")) > 500:
            raise ValueError("会议地点过长")
        return value


class ConferenceDetail(ConferenceUpdate):
    """返回会议基本资料、发布状态和当前编辑版本。

    Attributes:
        id: 记录的唯一编号。
        is_published: 该条内容是否已对外发布。
        updated_at: 该记录最近一次保存的时间。
    """

    id: str
    is_published: bool
    updated_at: datetime


class ConferenceTimelineUpdate(BaseModel):
    """完整时间配置表单，未发布时允许留空，已填写时间必须带时区。

    Attributes:
        submission_opens_at: 开始接收论文登记的时间。
        abstract_due_at: 登记新论文及修改作者身份的截止时间。
        paper_due_at: 保存完整原稿及正文的截止时间。
        review_starts_at: 已发布审稿任务向审稿人开放的时间。
        initial_review_due_at: 提交或修改正式初审的默认截止时间。
        rebuttal_starts_at: 作者回复与审稿人讨论的开始时间。
        rebuttal_due_at: 论文评审讨论的默认截止时间。
        reassessment_due_at: 审稿人提交复评意见的默认截止时间。
        decision_publish_at: 录用决定向作者发布的默认时间。
        final_due_at: 作者提交定稿的默认截止时间。
        registration_opens_at: 会议开放参会报名的时间。
        registration_due_at: 会议关闭参会报名的时间。
        starts_at: 本条记录对应活动或业务窗口的开始时间。
        ends_at: 本条记录对应活动或业务窗口的结束时间。
    """

    model_config = ConfigDict(extra="forbid")
    submission_opens_at: Annotated[datetime, AwareDatetime] | None = None
    abstract_due_at: Annotated[datetime, AwareDatetime] | None = None
    paper_due_at: Annotated[datetime, AwareDatetime] | None = None
    review_starts_at: Annotated[datetime, AwareDatetime] | None = None
    initial_review_due_at: Annotated[datetime, AwareDatetime] | None = None
    rebuttal_starts_at: Annotated[datetime, AwareDatetime] | None = None
    rebuttal_due_at: Annotated[datetime, AwareDatetime] | None = None
    reassessment_due_at: Annotated[datetime, AwareDatetime] | None = None
    decision_publish_at: Annotated[datetime, AwareDatetime] | None = None
    final_due_at: Annotated[datetime, AwareDatetime] | None = None
    registration_opens_at: Annotated[datetime, AwareDatetime] | None = None
    registration_due_at: Annotated[datetime, AwareDatetime] | None = None
    starts_at: Annotated[datetime, AwareDatetime] | None = None
    ends_at: Annotated[datetime, AwareDatetime] | None = None


class ConferenceTimeline(ConferenceTimelineUpdate):
    """返回会议名称、时间配置、发布事实及编辑版本。

    Attributes:
        id: 记录的唯一编号。
        name: 展示在页面上的名称。
        is_published: 该条内容是否已对外发布。
        published_at: 内容或业务结果首次发布的时间。
        updated_at: 该记录最近一次保存的时间。
        assignment_published: 该会议的评审分配方案是否已经公开给审稿人。
    """

    id: str
    name: str
    is_published: bool
    published_at: datetime | None
    updated_at: datetime
    assignment_published: bool = False
