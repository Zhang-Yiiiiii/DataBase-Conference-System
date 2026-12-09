"""定义公告、下载资料及委员会成员的请求和响应模型。"""

from datetime import datetime
from typing import Self
from urllib.parse import urlsplit
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator
from app.modules.papers.schemas import FileId
from app.core.constants import MAX_INT32


class AnnouncementForm(BaseModel):
    """表示管理员提交的会议公告、有效期和附件资料。

    Attributes:
        title: 页面列表中展示的标题。
        content: 用于存储或展示的当前内容。
        publisher_name: 公告显示的发布单位名称。
        valid_from: 公告开始生效的时间。
        valid_until: 公告有效期的结束时间。
        is_urgent: 公告是否在会议介绍页突出显示。
        pdf_file_id: 公告关联的 PDF 附件编号。
        is_published: 该条内容是否已对外发布。
    """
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
        """发布前填写正文、发布单位和有效期，起止时间按左闭右开处理。

        Returns:
            通过验证的当前表单实例。

        Raises:
            ValueError: 公告结束时间须晚于开始时间、发布前请填写正文、发布单位和完整有效期。
        """
        if self.valid_from and self.valid_until and self.valid_from >= self.valid_until:
            raise ValueError('公告结束时间须晚于开始时间')
        if self.is_published and not all((self.content, self.publisher_name, self.valid_from, self.valid_until)):
            raise ValueError('发布前请填写正文、发布单位和完整有效期')
        return self


class Announcement(AnnouncementForm):
    """表示会议门户中已保存的通知公告及其状态。

    Attributes:
        id: 记录的唯一编号。
        published_at: 内容或业务结果首次发布的时间。
        updated_at: 该记录最近一次保存的时间。
        etag: 与当前业务数据对应的编辑版本。
    """
    id: str
    published_at: datetime | None
    updated_at: datetime
    etag: str = ''


class ResourceForm(BaseModel):
    """表示管理员维护的公开下载资料及文件引用。

    Attributes:
        title: 页面列表中展示的标题。
        description: 对当前条目的说明文字。
        file_id: 关联的上传文件编号。
        display_order: 同类内容在页面中的排列顺序。
        is_published: 该条内容是否已对外发布。
    """
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=50000)
    file_id: FileId | None = None
    display_order: int = Field(default=0, ge=0, le=MAX_INT32)
    is_published: bool = False

    @model_validator(mode='after')
    def check_file(self) -> Self:
        """发布下载资料时必须先关联文件。

        Returns:
            通过验证的当前表单实例。

        Raises:
            ValueError: 发布前请上传文件。
        """
        if self.is_published and self.file_id is None:
            raise ValueError('发布前请上传文件')
        return self


class Resource(ResourceForm):
    """表示公开门户的一项可下载会议资料。

    Attributes:
        id: 记录的唯一编号。
        published_at: 内容或业务结果首次发布的时间。
        updated_at: 该记录最近一次保存的时间。
        etag: 与当前业务数据对应的编辑版本。
    """
    id: str
    published_at: datetime | None
    updated_at: datetime
    etag: str = ''


class MemberForm(BaseModel):
    """表示主席或委员会成员的姓名、主页及职务资料。

    Attributes:
        user_id: 目标用户账号的编号。
        name: 展示在页面上的名称。
        homepage_url: 用于公开展示的个人主页地址。
        biography: 会议成员或专家的简要介绍。
        display_order: 同类内容在页面中的排列顺序。
        positions: 成员在本会议担任的职务列表。
    """
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    user_id: FileId | None = None
    name: str = Field(min_length=1, max_length=100)
    homepage_url: str | None = Field(default=None, max_length=2048)
    biography: str | None = Field(default=None, min_length=1, max_length=50000)
    display_order: int = Field(default=0, ge=0, le=MAX_INT32)
    positions: list[str] = Field(min_length=1, max_length=20)

    @field_validator('homepage_url')
    @classmethod
    def check_url(cls, value: str | None) -> str | None:
        """主页只接受可打开的 HTTP 或 HTTPS 链接。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            通过校验的个人主页链接。未填写时返回 None。

        Raises:
            ValueError: 主页须为HTTP或HTTPS地址。
        """
        if value and (urlsplit(value).scheme not in {'http', 'https'} or not urlsplit(value).netloc):
            raise ValueError('主页须为HTTP或HTTPS地址')
        return value or None

    @field_validator('positions')
    @classmethod
    def check_positions(cls, values: list[str]) -> list[str]:
        """整理多职务，禁止空白、重复和超长职务。

        Args:
            values: 导入记录的原始列值。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。

        Raises:
            ValueError: 职务不能为空、重复或超过100字。
        """
        values = [value.strip() for value in values]
        if any(not value or len(value) > 100 for value in values) or len(set(values)) != len(values):
            raise ValueError('职务不能为空、重复或超过100字')
        return values


class Member(MemberForm):
    """表示会议门户中可由管理员修改的委员会成员资料。

    Attributes:
        id: 记录的唯一编号。
        etag: 与当前业务数据对应的编辑版本。
    """
    id: str
    etag: str = ''


class PublicMember(BaseModel):
    """表示访客可以查看的委员会成员公开资料。

    Attributes:
        id: 记录的唯一编号。
        name: 展示在页面上的名称。
        homepage_url: 用于公开展示的个人主页地址。
        biography: 会议成员或专家的简要介绍。
        display_order: 同类内容在页面中的排列顺序。
        positions: 成员在本会议担任的职务列表。
    """
    id: str
    name: str
    homepage_url: str | None
    biography: str | None
    display_order: int
    positions: list[str]
