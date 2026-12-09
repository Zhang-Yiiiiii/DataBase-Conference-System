"""提供会议专家管理的请求和响应模型。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import Self, Literal
from urllib.parse import urlsplit
from app.modules.auth.schemas import RegisterRequest
from app.core.constants import MAX_INT32


class ReviewerCreate(RegisterRequest):
    """单个添加审稿人的表单；已有邮箱只增加会议身份。

    Attributes:
        name: 展示在页面上的名称。
        institution: 账号或论文署名使用的工作单位。
        department: 工作单位下的二级单位或部门。
    """

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    institution: str = Field(min_length=1, max_length=200)
    department: str = Field(min_length=1, max_length=200)

class ReviewerItem(BaseModel):
    """会议管理员可见的审稿人资料；不包含密码和邮件正文。

    Attributes:
        user_id: 目标用户账号的编号。
        email: 用户邮箱地址。
        name: 展示在页面上的名称。
        institution: 账号或论文署名使用的工作单位。
        department: 工作单位下的二级单位或部门。
        review_capacity: 审稿人在本会议可以承担的任务上限。
        joined_at: 账号加入当前会议身份的时间。
    """

    user_id: str
    email: str
    name: str | None
    institution: str | None
    department: str | None
    review_capacity: int
    joined_at: datetime


class ReviewerAdded(BaseModel):
    """表示添加审稿人后的资料和身份创建结果。

    Attributes:
        reviewer: 审稿人的账号资料和会议审稿身份。
        account_created: 本次操作是否新建用户账号。
        membership_created: 本次操作是否新增会议身份。
    """
    reviewer: ReviewerItem
    account_created: bool
    membership_created: bool


class ReviewerList(BaseModel):
    """表示会议审稿人查询的当前页及匹配总数。

    Attributes:
        items: 当前页的业务记录。
        total: 符合查询条件的记录总数。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
    """
    items: list[ReviewerItem]
    total: int
    page: int
    page_size: int


class ReviewerKeyword(BaseModel):
    """一组中英文领域词，存储长度与现有数据库字段一致。

    Attributes:
        keyword_zh: 领域关键词的中文表示。
        keyword_en: 领域关键词的英文表示。
    """
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    keyword_zh: str = Field(min_length=1, max_length=100)
    keyword_en: str = Field(min_length=1, max_length=100)

    @field_validator('keyword_zh', 'keyword_en')
    @classmethod
    def check_bytes(cls, value: str) -> str:
        """字段最多 100 个 UTF-8 字节，保存前给出明确错误。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            经过本次处理得到的文本值。

        Raises:
            ValueError: 每个关键词最多100个UTF-8字节。
        """
        if len(value.encode('utf-8')) > 100 or len(value.lower().encode('utf-8')) > 100:
            raise ValueError('每个关键词最多100个UTF-8字节')
        return value


class ReviewerProfileUpdate(BaseModel):
    """本人在本会议的领域和容量，不接收用户编号或账号资料。

    Attributes:
        review_capacity: 审稿人在本会议可以承担的任务上限。
        keywords: 用于展示或匹配的领域关键词。
    """
    model_config = ConfigDict(extra='forbid')
    review_capacity: int = Field(ge=0, le=MAX_INT32, strict=True)
    keywords: list[ReviewerKeyword] = Field(max_length=100)

    @model_validator(mode='after')
    def check_duplicates(self) -> Self:
        """英文忽略大小写后不可重复，避免同一个领域被重复计分。

        Returns:
            通过验证的当前表单实例。

        Raises:
            ValueError: 英文关键词不能重复。
        """
        words = [item.keyword_en.lower() for item in self.keywords]
        if len(set(words)) != len(words):
            raise ValueError('英文关键词不能重复')
        return self


class ReviewerProfile(ReviewerProfileUpdate):
    """表示审稿人在指定会议的领域关键词和已占用容量。

    Attributes:
        assigned_count: 当前实际占用该审稿人容量的任务数。
        remaining_capacity: 本会议中该审稿人尚可承担的任务数。
    """
    assigned_count: int
    remaining_capacity: int


class ReviewerConference(BaseModel):
    """表示当前用户可以审稿的一场会议及会议身份。

    Attributes:
        conference_id: 目标会议的编号。
        conference_name: 关联会议的展示名称。
    """
    conference_id: str
    conference_name: str


class ReviewerConferenceList(BaseModel):
    """表示当前用户参与审稿的会议分页结果。

    Attributes:
        items: 当前页的业务记录。
        total: 符合查询条件的记录总数。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
    """
    items: list[ReviewerConference]
    total: int
    page: int
    page_size: int


class ReviewerImportData(ReviewerCreate):
    """CSV 校验后的单行数据，空白选填资料只在新建账号时使用。

    Attributes:
        institution: 账号或论文署名使用的工作单位。
        department: 工作单位下的二级单位或部门。
        gender: 用户资料中填写的性别选项。
        postal_code: 用于通信或署名单位的邮政编码。
        address: 用于通信的联系地址。
        homepage: 账号本人填写的个人主页链接。
        biography: 会议成员或专家的简要介绍。
        review_capacity: 审稿人在本会议可以承担的任务上限。
        keywords: 用于展示或匹配的领域关键词。
    """
    institution: str = Field(default='', max_length=200)
    department: str = Field(default='', max_length=200)
    gender: Literal['male', 'female', 'other', 'undisclosed'] | None = None
    postal_code: str | None = Field(default=None, max_length=20)
    address: str | None = Field(default=None, max_length=500)
    homepage: str | None = Field(default=None, max_length=2048)
    biography: str | None = Field(default=None, max_length=5000)
    review_capacity: int = Field(default=0, ge=0, le=MAX_INT32, strict=True)
    keywords: list[ReviewerKeyword] = Field(default_factory=list, max_length=100)

    @field_validator('homepage')
    @classmethod
    def check_homepage(cls, value: str | None) -> str | None:
        """网址仅保存 HTTP/HTTPS 地址，不访问网址或下载内容。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            通过校验的专家主页链接，留空时返回 None。

        Raises:
            ValueError: 主页须为完整的HTTP或HTTPS网址。
        """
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
        """复用会议资料校验，保证关键词规范化后不重复。

        Returns:
            通过验证的当前表单实例。
        """
        ReviewerProfileUpdate(review_capacity=self.review_capacity, keywords=self.keywords)
        return self


class ExpertImportRow(BaseModel):
    """预览和确认共用原始字符串字段；确认时服务端重新校验。

    Attributes:
        row_number: 记录在导入文件中对应的行号。
        values: 导入记录的原始列值。
    """
    model_config = ConfigDict(extra='forbid')
    row_number: int = Field(ge=2, le=501)
    values: dict[str, str]


class ExpertImportRequest(BaseModel):
    """表示会议管理员提交的批量专家导入申请。

    Attributes:
        kind: reviewer 导入审稿人，guest 导入报告嘉宾。
        rows: 带有原始行号的导入记录。
    """
    model_config = ConfigDict(extra='forbid')
    kind: Literal['reviewer', 'guest'] = 'reviewer'
    rows: list[ExpertImportRow] = Field(min_length=1, max_length=500)


class ExpertImportResultRow(ExpertImportRow):
    """表示专家导入一行的校验结果及预计或实际操作。

    Attributes:
        valid: 当前导入记录是否通过业务校验。
        action: 本行预检预计执行或确认后实际执行的操作。
        errors: 导入该行时发现的字段或业务错误。
    """
    valid: bool
    action: Literal['created', 'linked', 'skipped', 'failed']
    errors: list[str] = Field(default_factory=list)


class ExpertImportResult(BaseModel):
    """表示专家导入的逐行结果与分类汇总。

    Attributes:
        rows: 带有原始行号的导入记录。
        created: 本批次新建账号的行数。
        linked: 本批次为已有账号关联会议身份的行数。
        skipped: 因已具备所需会议身份而跳过的行数。
        failed: 未通过校验或保存失败的行数。
    """
    rows: list[ExpertImportResultRow]
    created: int = 0
    linked: int = 0
    skipped: int = 0
    failed: int = 0
