"""提供会议门户的请求和响应模型。"""

from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.conferences.schemas import ConferenceUpdate, ConferenceTimelineUpdate
from app.core.constants import MAX_BIGINT, MAX_INT32


class OrganizationInput(BaseModel):
    """组织单位的文字资料和已上传的 Logo 编号。

    Attributes:
        name: 展示在页面上的名称。
        organization_type: 单位身份，区分主办和协办。
        website_url: 组织单位对外展示的站点地址。
        logo_file_id: 单位标志使用的已上传图片编号。
        display_order: 同类内容在页面中的排列顺序。
    """

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    organization_type: Literal["host", "co_host"]
    website_url: str | None = None
    logo_file_id: str | None = None
    display_order: int = Field(default=0, ge=0, le=MAX_INT32)

    @field_validator("logo_file_id")
    @classmethod
    def check_logo_id(cls, value: str | None) -> str | None:
        """文件编号使用字符串传输，并限制在数据库编号范围内。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            通过编号范围校验的标志图片编号，或表示未选择图片的 None。

        Raises:
            ValueError: Logo文件编号不合法。
        """
        if value is not None and (not value.isascii() or not value.isdecimal() or len(value) > 19 or not 1 <= int(value) <= MAX_BIGINT):
            raise ValueError("Logo文件编号不合法")
        return value

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        """整理单位名称，并按当前数据库字段的字节上限检查。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            经过本次处理得到的文本值。

        Raises:
            ValueError: 单位名称为空或过长。
        """
        value = value.strip()
        if not value or len(value.encode("utf-8")) > 200:
            raise ValueError("单位名称为空或过长")
        return value

    @field_validator("website_url")
    @classmethod
    def clean_website(cls, value: str | None) -> str | None:
        """官网允许 HTTP 或 HTTPS 地址，空白保存为 None。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            经过校验和整理的单位官网链接。未填写时返回 None。

        Raises:
            ValueError: 请填写有效的官网地址。
        """
        if value is None or not value.strip():
            return None
        value = value.strip()
        try:
            parts = urlsplit(value)
            valid = (parts.scheme in {"http", "https"} and bool(parts.hostname)
                     and parts.username is None and parts.password is None
                     and not any(character.isspace() for character in value))
            parts.port
        except ValueError:
            valid = False
        if not valid or len(value.encode("utf-8")) > 2048:
            raise ValueError("请填写有效的官网地址")
        return value


class Organization(OrganizationInput):
    """表示公开门户中的主办或协办单位及展示编号。

    Attributes:
        id: 记录的唯一编号。
    """

    id: str


class OrganizationList(BaseModel):
    """表示会议全部组织单位资料和共享编辑版本。

    Attributes:
        items: 当前页的业务记录。
        updated_at: 该记录最近一次保存的时间。
    """

    items: list[Organization]
    updated_at: datetime


class PublicationInput(BaseModel):
    """表示会议管理员选择的门户发布或下架操作。

    Attributes:
        is_published: 该条内容是否已对外发布。
    """

    model_config = ConfigDict(extra="forbid")
    is_published: bool = Field(strict=True)


class PublicationStatus(BaseModel):
    """发布前的缺失项，以及当前发布状态和版本。

    Attributes:
        id: 记录的唯一编号。
        name: 展示在页面上的名称。
        is_published: 该条内容是否已对外发布。
        published_at: 内容或业务结果首次发布的时间。
        updated_at: 该记录最近一次保存的时间。
        missing_fields: 发布会议前还需补齐的资料项。
    """

    id: str
    name: str
    is_published: bool
    published_at: datetime | None
    updated_at: datetime
    missing_fields: list[str]


class PublicConferenceItem(BaseModel):
    """表示公开会议列表中供访客浏览的会议信息。

    Attributes:
        id: 记录的唯一编号。
        name: 展示在页面上的名称。
        introduction: 门户展示的会议介绍。
        venue: 会议举办地点。
        starts_at: 本条记录对应活动或业务窗口的开始时间。
        ends_at: 本条记录对应活动或业务窗口的结束时间。
        submission_opens_at: 开始接收论文登记的时间。
        abstract_due_at: 登记新论文及修改作者身份的截止时间。
        paper_due_at: 保存完整原稿及正文的截止时间。
    """

    id: str
    name: str
    introduction: str | None
    venue: str | None
    starts_at: datetime | None
    ends_at: datetime | None
    submission_opens_at: datetime | None = None
    abstract_due_at: datetime | None = None
    paper_due_at: datetime | None = None


class PublicConferenceList(BaseModel):
    """表示访客可查看的已发布会议分页查询结果。

    Attributes:
        items: 当前页的业务记录。
        total: 符合查询条件的记录总数。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
    """

    items: list[PublicConferenceItem]
    total: int
    page: int
    page_size: int


class PublicConference(ConferenceUpdate, ConferenceTimelineUpdate):
    """公开会议基本资料和日期，不包含内部权限及分配状态。

    Attributes:
        id: 记录的唯一编号。
        organizations: 会议信息中展示的主办和协办单位。
    """

    id: str
    organizations: list[Organization] = Field(default_factory=list)
