"""提供论文投稿的请求和响应模型。"""

from typing import Annotated, Literal, Self
from datetime import datetime

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator, model_validator
from app.modules.files.schemas import FileUploaded
from app.core.constants import MAX_BIGINT, MAX_INT32


def check_file_id(value: str) -> str:
    """检查字符串文件编号，范围与数据库 BIGINT 一致。

    Args:
        value: 待校验或清洗的输入值。

    Returns:
        经过本次处理得到的文本值。

    Raises:
        ValueError: 文件编号超出范围。
    """
    if int(value) > MAX_BIGINT:
        raise ValueError('文件编号超出范围')
    return value


FileId = Annotated[str, StringConstraints(pattern=r'^[1-9][0-9]*$', max_length=19), AfterValidator(check_file_id)]
AffiliationKey = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]

class PaperKeywordInput(BaseModel):
    """表示作者登记论文时填写的一组中英文关键词。

    Attributes:
        keyword_zh: 领域关键词的中文表示。
        keyword_en: 领域关键词的英文表示。
    """

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    keyword_zh: str = Field(min_length=1, max_length=100)
    keyword_en: str = Field(min_length=1, max_length=100)


class PaperAffiliationInput(BaseModel):
    """登记论文时填写的署名单位，client_key 用于关联作者。

    Attributes:
        id: 记录的唯一编号。
        client_key: 表单内用于关联单位和作者的临时标识。
        institution: 账号或论文署名使用的工作单位。
        department: 工作单位下的二级单位或部门。
        postal_code: 用于通信或署名单位的邮政编码。
    """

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
    """表示一位论文作者的署名资料及其选填的单位关联。

    Attributes:
        id: 记录的唯一编号。
        name: 展示在页面上的名称。
        pinyin: 作者姓名的拼音。
        email: 用户邮箱地址。
        author_order: 作者在论文署名中的排列位置。
        is_co_first: 作者是否标记为共同第一作者。
        corresponding_order: 作者作为通讯作者的排序，空值表示未担任。
        affiliation_keys: 本次表单中作者选择的署名单位标识。
    """

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

    id: FileId | None = None
    name: str = Field(min_length=1, max_length=100)
    pinyin: str = Field(min_length=1, max_length=200)
    email: EmailStr = Field(max_length=254)
    author_order: int = Field(ge=1, le=MAX_INT32, strict=True)
    is_co_first: bool = Field(default=False, strict=True)
    corresponding_order: int | None = Field(default=None, ge=1, le=MAX_INT32, strict=True)
    affiliation_keys: list[AffiliationKey] = Field(min_length=1)

    @field_validator('email', mode='before')
    @classmethod
    def strip_email(cls, value: object) -> object:
        """整理作者邮箱首尾空白以便校验并关联账号。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            本次论文投稿操作取得的 object 结果。
        """
        return value.strip() if isinstance(value, str) else value

    @field_validator('email')
    @classmethod
    def normalize_email(cls, value: str) -> str:
        """按项目账号规则统一小写，供查重及账号关联使用。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            经过本次处理得到的文本值。
        """
        return value.lower()

    @field_validator('affiliation_keys')
    @classmethod
    def check_affiliation_keys(cls, values: list[str]) -> list[str]:
        """同一作者不能重复选择同一个单位。

        Args:
            values: 导入记录的原始列值。

        Returns:
            符合业务查询条件的记录列表，无匹配时返回空列表。

        Raises:
            ValueError: 作者的署名单位不能重复。
        """
        if len(values) != len(set(values)):
            raise ValueError('作者的署名单位不能重复')
        return values


class PaperForm(BaseModel):
    """登记和修改共用的论文内容，已有作者及单位可携带持久编号。

    Attributes:
        paper_type: 论文在投稿和评审中使用的类型。
        title_zh: 论文的中文标题。
        title_en: 论文的英文标题。
        abstract_zh: 论文的中文摘要。
        abstract_en: 论文的英文摘要。
        keywords: 用于展示或匹配的领域关键词。
        affiliations: 论文可供作者选择的署名单位。
        authors: 论文按署名顺序记录的作者。
        body_file_id: 论文正文对应的已上传文件编号。
        attachment_file_ids: 稿件关联的补充材料文件编号列表。
    """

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

        此时各子模型已完成字段校验；账号身份、投稿时间和文件权限交给服务层检查。校验成功返回当前模型，不改变作者填写的展示顺序。

        Returns:
            通过验证的当前表单实例。

        Raises:
            ValueError: 英文关键词不能重复、单位临时标识不能重复、作者邮箱不能重复。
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
        """所有持久编号由数据库在首次保存时生成。

        Returns:
            通过验证的当前表单实例。

        Raises:
            ValueError: 登记时不能指定作者或单位编号。
        """
        if any(item.id is not None for item in self.authors) or any(item.id is not None for item in self.affiliations):
            raise ValueError('登记时不能指定作者或单位编号')
        return self


class PaperUpdate(PaperForm):
    """完整修改表单，已有项目保留 id，新项目 id 留空。"""


class PaperRegistered(BaseModel):
    """登记成功后返回内部编号及展示用的正式论文编号。

    Attributes:
        id: 记录的唯一编号。
        paper_number: 分配给论文并对用户展示的编号。
    """

    id: str
    paper_number: str


class PaperAffiliation(BaseModel):
    """已保存的署名单位，返回持久编号。

    Attributes:
        id: 记录的唯一编号。
        institution: 账号或论文署名使用的工作单位。
        department: 工作单位下的二级单位或部门。
        postal_code: 用于通信或署名单位的邮政编码。
    """

    id: str
    institution: str
    department: str
    postal_code: str


class PaperAuthor(BaseModel):
    """作者展示资料，单位关联使用持久编号，不暴露关联账号 ID。

    Attributes:
        id: 记录的唯一编号。
        name: 展示在页面上的名称。
        pinyin: 作者姓名的拼音。
        email: 用户邮箱地址。
        author_order: 作者在论文署名中的排列位置。
        is_co_first: 作者是否标记为共同第一作者。
        corresponding_order: 作者作为通讯作者的排序，空值表示未担任。
        affiliation_ids: 该作者关联的署名单位编号。
    """

    id: str
    name: str
    pinyin: str
    email: str
    author_order: int
    is_co_first: bool
    corresponding_order: int | None
    affiliation_ids: list[str] = Field(default_factory=list)


class PaperListItem(PaperRegistered):
    """表示当前提交人投稿列表中的论文摘要信息。

    Attributes:
        conference_id: 目标会议的编号。
        conference_name: 关联会议的展示名称。
        title_zh: 论文的中文标题。
        title_en: 论文的英文标题。
        paper_type: 论文在投稿和评审中使用的类型。
        abstract_zh: 论文的中文摘要。
        author_names: 论文署名作者的展示名单。
        created_at: 该记录首次建立的时间。
        eligibility: 当前送审资格判定结果。
        eligibility_checked_at: 判定论文送审资格的实际时间。
        withdrawn_at: 投稿人办理撤稿的时间。
        exited_at: 已录用论文办理退出会议的时间。
    """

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
    """仅包含当前账号提交论文的分页结果。

    Attributes:
        items: 当前页的业务记录。
        total: 符合查询条件的记录总数。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
    """

    items: list[PaperListItem]
    total: int
    page: int
    page_size: int


class PaperMilestone(BaseModel):
    """表示论文进度上已经发生的一项业务事件。

    Attributes:
        label: 用于向用户说明当前事件的文字。
        occurred_at: 当前业务事件发生的时间。
    """
    label: str
    occurred_at: datetime


class PaperDetail(PaperListItem):
    """提交人查看的原稿详情及版本，后续修改将复用 updated_at。

    Attributes:
        timeline: 已发生且对当前账号可见的论文进度事件。
        abstract_en: 论文的英文摘要。
        updated_at: 该记录最近一次保存的时间。
        body_file_id: 论文正文对应的已上传文件编号。
        attachment_file_ids: 稿件关联的补充材料文件编号列表。
        authors: 论文按署名顺序记录的作者。
        affiliations: 论文可供作者选择的署名单位。
        keywords: 用于展示或匹配的领域关键词。
        withdrawn_at: 投稿人办理撤稿的时间。
        exited_at: 已录用论文办理退出会议的时间。
        submission_opens_at: 开始接收论文登记的时间。
        abstract_due_at: 登记新论文及修改作者身份的截止时间。
        paper_due_at: 保存完整原稿及正文的截止时间。
        can_edit: 当前账号是否可以修改相应资料。
        authors_locked: 作者身份是否已按摘要截止时间锁定。
        body_file: 用于预览或下载的正文字段及文件信息。
        attachments: 可供本次业务查看的补充附件。
        can_delete: 当前账号是否可以删除相应记录。
        can_withdraw: 当前账号是否可以撤回论文。
        withdrawal_reason: 投稿人填写的撤稿原因。
    """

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
    """提交人填写的撤稿原因，空白内容不能提交。

    Attributes:
        reason: 产生当前业务状态或执行操作的具体原因。
    """

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=500)
