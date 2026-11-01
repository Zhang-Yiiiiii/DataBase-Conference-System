from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.conferences.schemas import ConferenceUpdate, ConferenceTimelineUpdate


class OrganizationInput(BaseModel):
    """组织单位的文字资料和已上传的Logo编号。"""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    organization_type: Literal["host", "co_host"]
    website_url: str | None = None
    logo_file_id: str | None = None
    display_order: int = Field(default=0, ge=0, le=2147483647)

    @field_validator("logo_file_id")
    @classmethod
    def check_logo_id(cls, value: str | None) -> str | None:
        """文件编号使用字符串传输，并限制在数据库编号范围内。"""
        if value is not None and (not value.isascii() or not value.isdecimal() or len(value) > 19 or not 1 <= int(value) <= 9223372036854775807):
            raise ValueError("Logo文件编号不合法")
        return value

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        """整理单位名称，并按当前数据库字段的字节上限检查。"""
        value = value.strip()
        if not value or len(value.encode("utf-8")) > 200:
            raise ValueError("单位名称为空或过长")
        return value

    @field_validator("website_url")
    @classmethod
    def clean_website(cls, value: str | None) -> str | None:
        """官网允许HTTP或HTTPS地址，空白保存为None。"""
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
    """组织单位的展示资料与编号。"""

    id: str


class OrganizationList(BaseModel):
    """单位列表与会议共享编辑版本。"""

    items: list[Organization]
    updated_at: datetime


class PublicationInput(BaseModel):
    """会议管理员选择发布或下架。"""

    model_config = ConfigDict(extra="forbid")
    is_published: bool = Field(strict=True)


class PublicationStatus(BaseModel):
    """发布前的缺失项，以及当前发布状态和版本。"""

    id: str
    name: str
    is_published: bool
    published_at: datetime | None
    updated_at: datetime
    missing_fields: list[str]


class PublicConferenceItem(BaseModel):
    """访客列表展示的会议摘要。"""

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
    """已发布会议的分页列表。"""

    items: list[PublicConferenceItem]
    total: int
    page: int
    page_size: int


class PublicConference(ConferenceUpdate, ConferenceTimelineUpdate):
    """公开会议基本资料和日期，不包含内部权限及分配状态。"""

    id: str
    organizations: list[Organization] = Field(default_factory=list)
