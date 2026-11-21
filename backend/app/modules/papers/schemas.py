from typing import Annotated, Literal, Self
from datetime import datetime

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator, model_validator
from app.modules.files.schemas import FileUploaded


def check_file_id(value: str) -> str:
    """检查字符串文件编号，范围与数据库BIGINT一致。"""
    if int(value) > 9223372036854775807:
        raise ValueError('文件编号超出范围')
    return value


FileId = Annotated[str, StringConstraints(pattern=r'^[1-9][0-9]*$', max_length=19), AfterValidator(check_file_id)]
AffiliationKey = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]

class PaperKeywordInput(BaseModel):
    """一组中英文关键词，由投稿表单传入。"""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    keyword_zh: str = Field(min_length=1, max_length=100)
    keyword_en: str = Field(min_length=1, max_length=100)


class PaperAffiliationInput(BaseModel):
    """登记论文时填写的署名单位，client_key用于关联作者。"""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    id: FileId | None = None
    client_key: AffiliationKey
    institution: str = Field(min_length=1, max_length=200)
    department: str = Field(min_length=1, max_length=200)
    postal_code: str = Field(min_length=1, max_length=20)


class PaperAuthorInput(BaseModel):
    """一位署名作者，affiliation_keys对应本次表单的单位标识。"""

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

    id: FileId | None = None
    name: str = Field(min_length=1, max_length=100)
    pinyin: str = Field(min_length=1, max_length=200)
    email: EmailStr = Field(max_length=254)
    author_order: int = Field(ge=1, le=2147483647, strict=True)
    is_co_first: bool = Field(default=False, strict=True)
    corresponding_order: int | None = Field(default=None, ge=1, le=2147483647, strict=True)
    affiliation_keys: list[AffiliationKey] = Field(min_length=1)

    @field_validator('email', mode='before')
    @classmethod
    def strip_email(cls, value: object) -> object:
        """先整理邮箱首尾空白，再交给EmailStr检查格式。"""
        return value.strip() if isinstance(value, str) else value

    @field_validator('email')
    @classmethod
    def normalize_email(cls, value: str) -> str:
        """按项目账号规则统一小写，供查重及账号关联使用。"""
        return value.lower()

    @field_validator('affiliation_keys')
    @classmethod
    def check_affiliation_keys(cls, values: list[str]) -> list[str]:
        """同一作者不能重复选择同一个单位。"""
        if len(values) != len(set(values)):
            raise ValueError('作者的署名单位不能重复')
        return values


class PaperForm(BaseModel):
    """登记和修改共用的论文内容，已有作者及单位可携带持久编号。"""

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

    paper_type: Literal['research', 'review', 'application']
    title_zh: str = Field(min_length=1, max_length=500)
    title_en: str = Field(min_length=1, max_length=500)
    abstract_zh: str = Field(min_length=1, max_length=10000)
    abstract_en: str = Field(min_length=1, max_length=10000)
    keywords: list[PaperKeywordInput] = Field(min_length=3, max_length=5)
    affiliations: list[PaperAffiliationInput] = Field(min_length=1)
    authors: list[PaperAuthorInput] = Field(min_length=1)
    body_file_id: FileId | None = None
    attachment_file_ids: list[FileId] = Field(default_factory=list, max_length=5)

    @model_validator(mode='after')
    def check_relations(self) -> Self:
        """检查整个表单中的重复项目、通讯作者和单位引用。

        此时各子模型已完成字段校验；账号身份、投稿时间和文件权限交给服务层检查。
        校验成功返回当前模型，不改变作者填写的展示顺序。
        """
        keyword_keys = [item.keyword_en.lower() for item in self.keywords]
        if len(keyword_keys) != len(set(keyword_keys)):
            raise ValueError('英文关键词不能重复')

        unit_keys = [item.client_key for item in self.affiliations]
        if len(unit_keys) != len(set(unit_keys)):
            raise ValueError('单位临时标识不能重复')
        known_units = set(unit_keys)
        emails = [author.email for author in self.authors]
        orders = [author.author_order for author in self.authors]
        corresponding_orders = [author.corresponding_order for author in self.authors if author.corresponding_order is not None]
        if len(emails) != len(set(emails)):
            raise ValueError('作者邮箱不能重复')
        if len(orders) != len(set(orders)):
            raise ValueError('作者署名次序不能重复')
        if not corresponding_orders:
            raise ValueError('至少需要一位通讯作者')
        if len(corresponding_orders) != len(set(corresponding_orders)):
            raise ValueError('通讯作者次序不能重复')
        for author in self.authors:
            if not set(author.affiliation_keys).issubset(known_units):
                raise ValueError('作者只能关联本次表单中的单位')

        file_ids = self.attachment_file_ids
        if len(file_ids) != len(set(file_ids)):
            raise ValueError('补充文件不能重复')
        if self.body_file_id is not None and self.body_file_id in file_ids:
            raise ValueError('正文和补充文件不能使用同一个文件')
        for items in (self.authors, self.affiliations):
            ids = [item.id for item in items if item.id is not None]
            if len(ids) != len(set(ids)):
                raise ValueError('已有作者或单位编号不能重复')
        return self


class PaperCreate(PaperForm):
    """新登记不能指定已有作者或单位编号。"""

    @model_validator(mode='after')
    def check_new_items(self) -> Self:
        """所有持久编号由数据库在首次保存时生成。"""
        if any(item.id is not None for item in self.authors) or any(item.id is not None for item in self.affiliations):
            raise ValueError('登记时不能指定作者或单位编号')
        return self


class PaperUpdate(PaperForm):
    """完整修改表单，已有项目保留id，新项目id留空。"""


class PaperRegistered(BaseModel):
    """登记成功后返回内部编号及展示用的正式论文编号。"""

    id: str
    paper_number: str


class PaperAffiliation(BaseModel):
    """已保存的署名单位，返回持久编号。"""

    id: str
    institution: str
    department: str
    postal_code: str


class PaperAuthor(BaseModel):
    """作者展示资料，单位关联使用持久编号，不暴露关联账号ID。"""

    id: str
    name: str
    pinyin: str
    email: str
    author_order: int
    is_co_first: bool
    corresponding_order: int | None
    affiliation_ids: list[str] = Field(default_factory=list)


class PaperListItem(PaperRegistered):
    """本人论文列表中的基本信息。"""

    conference_id: str
    conference_name: str
    title_zh: str
    title_en: str
    paper_type: str
    abstract_zh: str
    author_names: str
    created_at: datetime
    eligibility: Literal['pending', 'eligible', 'ineligible'] = 'pending'
    eligibility_checked_at: datetime | None = None
    withdrawn_at: datetime | None = None
    exited_at: datetime | None = None


class PaperList(BaseModel):
    """仅包含当前账号提交论文的分页结果。"""

    items: list[PaperListItem]
    total: int
    page: int
    page_size: int


class PaperMilestone(BaseModel):
    label: str
    occurred_at: datetime


class PaperDetail(PaperListItem):
    """提交人查看的原稿详情及版本，后续修改将复用updated_at。"""

    timeline: list[PaperMilestone] = Field(default_factory=list)
    abstract_en: str
    updated_at: datetime
    body_file_id: str | None
    attachment_file_ids: list[str] = Field(default_factory=list)
    authors: list[PaperAuthor] = Field(default_factory=list)
    affiliations: list[PaperAffiliation] = Field(default_factory=list)
    keywords: list[PaperKeywordInput] = Field(default_factory=list)
    withdrawn_at: datetime | None = None
    exited_at: datetime | None = None
    submission_opens_at: datetime | None = None
    abstract_due_at: datetime | None = None
    paper_due_at: datetime | None = None
    can_edit: bool = False
    authors_locked: bool = True
    body_file: FileUploaded | None = None
    attachments: list[FileUploaded] = Field(default_factory=list)
    can_delete: bool = False
    can_withdraw: bool = False
    withdrawal_reason: str | None = None


class PaperWithdrawal(BaseModel):
    """提交人填写的撤稿原因，空白内容不能提交。"""

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=500)
