from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import Self, Literal
from urllib.parse import urlsplit
from app.modules.auth.schemas import RegisterRequest


class ReviewerCreate(RegisterRequest):
    """单个添加审稿人的表单；已有邮箱只增加会议身份。"""

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    institution: str = Field(min_length=1, max_length=200)
    department: str = Field(min_length=1, max_length=200)

class ReviewerItem(BaseModel):
    """会议管理员可见的审稿人资料；不包含密码和邮件正文。"""

    user_id: str
    email: str
    name: str | None
    institution: str | None
    department: str | None
    review_capacity: int
    joined_at: datetime


class ReviewerAdded(BaseModel):
    reviewer: ReviewerItem
    account_created: bool
    membership_created: bool


class ReviewerList(BaseModel):
    items: list[ReviewerItem]
    total: int
    page: int
    page_size: int


class ReviewerKeyword(BaseModel):
    """一组中英文领域词，存储长度与现有数据库字段一致。"""
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    keyword_zh: str = Field(min_length=1, max_length=100)
    keyword_en: str = Field(min_length=1, max_length=100)

    @field_validator('keyword_zh', 'keyword_en')
    @classmethod
    def check_bytes(cls, value: str) -> str:
        """字段最多100个UTF-8字节，保存前给出明确错误。"""
        if len(value.encode('utf-8')) > 100 or len(value.lower().encode('utf-8')) > 100:
            raise ValueError('每个关键词最多100个UTF-8字节')
        return value


class ReviewerProfileUpdate(BaseModel):
    """本人在本会议的领域和容量，不接收用户编号或账号资料。"""
    model_config = ConfigDict(extra='forbid')
    review_capacity: int = Field(ge=0, le=2147483647, strict=True)
    keywords: list[ReviewerKeyword] = Field(max_length=100)

    @model_validator(mode='after')
    def check_duplicates(self) -> Self:
        """英文忽略大小写后不可重复，避免同一个领域被重复计分。"""
        words = [item.keyword_en.lower() for item in self.keywords]
        if len(set(words)) != len(words):
            raise ValueError('英文关键词不能重复')
        return self


class ReviewerProfile(ReviewerProfileUpdate):
    assigned_count: int
    remaining_capacity: int


class ReviewerConference(BaseModel):
    conference_id: str
    conference_name: str


class ReviewerConferenceList(BaseModel):
    items: list[ReviewerConference]
    total: int
    page: int
    page_size: int


class ReviewerImportData(ReviewerCreate):
    """CSV校验后的单行数据，空白选填资料只在新建账号时使用。"""
    institution: str = Field(default='', max_length=200)
    department: str = Field(default='', max_length=200)
    gender: Literal['male', 'female', 'other', 'undisclosed'] | None = None
    postal_code: str | None = Field(default=None, max_length=20)
    address: str | None = Field(default=None, max_length=500)
    homepage: str | None = Field(default=None, max_length=2048)
    biography: str | None = Field(default=None, max_length=5000)
    review_capacity: int = Field(default=0, ge=0, le=2147483647, strict=True)
    keywords: list[ReviewerKeyword] = Field(default_factory=list, max_length=100)

    @field_validator('homepage')
    @classmethod
    def check_homepage(cls, value: str | None) -> str | None:
        """网址仅保存HTTP/HTTPS地址，不访问网址或下载内容。"""
        if value is not None:
            try:
                parts = urlsplit(value)
                if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
                    raise ValueError('主页须为完整的HTTP或HTTPS网址')
                _ = parts.port
            except ValueError:
                raise ValueError('主页须为完整的HTTP或HTTPS网址') from None
        return value

    @model_validator(mode='after')
    def check_profile(self) -> Self:
        """复用会议资料校验，保证关键词规范化后不重复。"""
        ReviewerProfileUpdate(review_capacity=self.review_capacity, keywords=self.keywords)
        return self


class ExpertImportRow(BaseModel):
    """预览和确认共用原始字符串字段；确认时服务端重新校验。"""
    model_config = ConfigDict(extra='forbid')
    row_number: int = Field(ge=2, le=501)
    values: dict[str, str]


class ExpertImportRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['reviewer', 'guest'] = 'reviewer'
    rows: list[ExpertImportRow] = Field(min_length=1, max_length=500)


class ExpertImportResultRow(ExpertImportRow):
    valid: bool
    action: Literal['created', 'linked', 'skipped', 'failed']
    errors: list[str] = Field(default_factory=list)


class ExpertImportResult(BaseModel):
    rows: list[ExpertImportResultRow]
    created: int = 0
    linked: int = 0
    skipped: int = 0
    failed: int = 0
