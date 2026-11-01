from datetime import datetime
from typing import Annotated
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator


# 会议公开前应填写的基本内容，发布后编辑也沿用这组要求
REQUIRED_CONFERENCE_CONTENT = (
    ("introduction", "会议介绍"), ("call_for_papers", "征文说明"),
    ("writing_requirements", "论文写作要求"), ("venue", "会议地点"),
)


class ConferenceCreate(BaseModel):
    """创建会议的输入，管理员编号来自平台端选择的已有用户。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    admin_user_ids: list[int] = Field(min_length=1)

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: object) -> object:
        """去除会议名称首尾空白，再由字段规则检查长度。"""
        return value.strip() if isinstance(value, str) else value

    @field_validator("admin_user_ids", mode="before")
    @classmethod
    def check_admin_ids(cls, value: object) -> object:
        """检查管理员编号，并将前端传来的十进制字符串转换为整数。

        value：尚未经过字段校验的请求值。只接受正整数或十进制编号字符串，
        范围对应数据库 BIGINT；同一个管理员不能重复选择。
        """
        if not isinstance(value, list):
            raise ValueError("请选择会议管理员")
        result: list[int] = []
        for item in value:
            if isinstance(item, str) and item.isascii() and item.isdecimal() and len(item) <= 19:
                item = int(item)
            if type(item) is not int or not 1 <= item <= 9223372036854775807:
                raise ValueError("管理员编号格式不正确")
            result.append(item)
        if len(result) != len(set(result)):
            raise ValueError("不能重复选择同一位管理员")
        return result


class ConferenceResponse(BaseModel):
    """ 创建会议成功的时候返回 """
    id: str


class ConferenceListItem(BaseModel):
    """会议列表中展示的编号、名称和发布状态。"""

    id: str
    name: str
    is_published: bool


class ConferenceListResponse(BaseModel):
    """当前页会议及符合条件的总数。"""

    items: list[ConferenceListItem]
    total: int
    page: int
    page_size: int


class ConferenceUpdate(BaseModel):
    """会议基本资料编辑表单，空白的可选内容保存为None。"""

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
        """先整理名称首尾空白，再检查长度。"""
        return value.strip() if isinstance(value, str) else value

    @field_validator("introduction", "call_for_papers", "writing_requirements", "venue",
                     "accommodation_info", "transport_info", mode="before")
    @classmethod
    def clean_optional_text(cls, value: object) -> object:
        """把可选文本中的纯空白统一转成None。"""
        return value.strip() or None if isinstance(value, str) else value

    @field_validator("venue")
    @classmethod
    def check_venue_length(cls, value: str | None) -> str | None:
        """地点按当前数据库VARCHAR(500)的UTF-8字节上限检查。"""
        if value is not None and len(value.encode("utf-8")) > 500:
            raise ValueError("会议地点过长")
        return value


class ConferenceDetail(ConferenceUpdate):
    """返回会议基本资料、发布状态和当前编辑版本。"""

    id: str
    is_published: bool
    updated_at: datetime


class ConferenceTimelineUpdate(BaseModel):
    """完整时间配置表单，未发布时允许留空，已填写时间必须带时区。"""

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
    """返回会议名称、时间配置、发布事实及编辑版本。"""

    id: str
    name: str
    is_published: bool
    published_at: datetime | None
    updated_at: datetime
    assignment_published: bool = False
