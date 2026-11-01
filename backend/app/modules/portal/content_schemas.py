from datetime import datetime
from typing import Self
from urllib.parse import urlsplit
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator
from app.modules.papers.schemas import FileId


class AnnouncementForm(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=200)
    content: str | None = Field(default=None, min_length=1, max_length=50000)
    publisher_name: str | None = Field(default=None, min_length=1, max_length=200)
    valid_from: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None
    is_urgent: bool = False
    pdf_file_id: FileId | None = None
    is_published: bool = False

    @model_validator(mode='after')
    def check_publication(self) -> Self:
        """发布前填写正文、发布单位和有效期，起止时间按左闭右开处理。"""
        if self.valid_from and self.valid_until and self.valid_from >= self.valid_until:
            raise ValueError('公告结束时间须晚于开始时间')
        if self.is_published and not all((self.content, self.publisher_name, self.valid_from, self.valid_until)):
            raise ValueError('发布前请填写正文、发布单位和完整有效期')
        return self


class Announcement(AnnouncementForm):
    id: str
    published_at: datetime | None
    updated_at: datetime
    etag: str = ''


class ResourceForm(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=50000)
    file_id: FileId | None = None
    display_order: int = Field(default=0, ge=0, le=2147483647)
    is_published: bool = False

    @model_validator(mode='after')
    def check_file(self) -> Self:
        """发布下载资料时必须先关联文件。"""
        if self.is_published and self.file_id is None:
            raise ValueError('发布前请上传文件')
        return self


class Resource(ResourceForm):
    id: str
    published_at: datetime | None
    updated_at: datetime
    etag: str = ''


class MemberForm(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    user_id: FileId | None = None
    name: str = Field(min_length=1, max_length=100)
    homepage_url: str | None = Field(default=None, max_length=2048)
    biography: str | None = Field(default=None, min_length=1, max_length=50000)
    display_order: int = Field(default=0, ge=0, le=2147483647)
    positions: list[str] = Field(min_length=1, max_length=20)

    @field_validator('homepage_url')
    @classmethod
    def check_url(cls, value: str | None) -> str | None:
        """主页只接受可打开的HTTP或HTTPS链接。"""
        if value and (urlsplit(value).scheme not in {'http', 'https'} or not urlsplit(value).netloc):
            raise ValueError('主页须为HTTP或HTTPS地址')
        return value or None

    @field_validator('positions')
    @classmethod
    def check_positions(cls, values: list[str]) -> list[str]:
        """整理多职务，禁止空白、重复和超长职务。"""
        values = [value.strip() for value in values]
        if any(not value or len(value) > 100 for value in values) or len(set(values)) != len(values):
            raise ValueError('职务不能为空、重复或超过100字')
        return values


class Member(MemberForm):
    id: str
    etag: str = ''


class PublicMember(BaseModel):
    id: str
    name: str
    homepage_url: str | None
    biography: str | None
    display_order: int
    positions: list[str]
