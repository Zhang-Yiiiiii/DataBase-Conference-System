"""提供论文定稿的请求和响应模型。"""

from datetime import datetime
from typing import Literal, Self
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator
from app.modules.papers.schemas import FileId, PaperAuthor, PaperAffiliation
from app.modules.files.schemas import FileUploaded
from app.core.constants import MAX_INT32


class FinalContent(BaseModel):
    """表示定稿可编辑的标题、摘要、正文及补充材料。

    Attributes:
        title_zh: 论文的中文标题。
        title_en: 论文的英文标题。
        abstract_zh: 论文的中文摘要。
        abstract_en: 论文的英文摘要。
        body_file_id: 论文正文对应的已上传文件编号。
        attachment_file_ids: 稿件关联的补充材料文件编号列表。
    """
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title_zh: str = Field(min_length=1, max_length=500)
    title_en: str = Field(min_length=1, max_length=500)
    abstract_zh: str = Field(min_length=1, max_length=10000)
    abstract_en: str = Field(min_length=1, max_length=10000)
    body_file_id: FileId | None = None
    attachment_file_ids: list[FileId] = Field(default_factory=list, max_length=5)

    @model_validator(mode='after')
    def unique_files(self) -> Self:
        """正文与附件分开选择，同一附件只提交一次。

        Returns:
            通过验证的当前表单实例。

        Raises:
            ValueError: 正文与补充材料编号不能重复。
        """
        ids = self.attachment_file_ids
        if len(ids) != len(set(ids)) or self.body_file_id in ids:
            raise ValueError('正文与补充材料编号不能重复')
        return self


class FinalSubmit(FinalContent):
    """表示作者正式提交定稿时填写的内容。

    Attributes:
        body_file_id: 论文正文对应的已上传文件编号。
        expected_version: 此次提交或检查所依据的定稿轮次。
    """
    body_file_id: FileId
    expected_version: int = Field(ge=0, le=2147483646, strict=True)


class FinalCheckInput(BaseModel):
    """表示管理员对当前定稿提出的结论和修改意见。

    Attributes:
        expected_version: 此次提交或检查所依据的定稿轮次。
        result: 本次提交、校验或检查所得的业务结果。
        comment: 管理员记录的检查意见和修改说明。
        special_revision_due_at: 退回后单独设置的定稿修改截止时间。
    """
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    expected_version: int = Field(ge=1, le=MAX_INT32, strict=True)
    result: Literal['pass', 'return']
    comment: str | None = Field(default=None, min_length=1, max_length=10000)
    special_revision_due_at: AwareDatetime | None = None

    @model_validator(mode='after')
    def check_return(self) -> Self:
        """退回需要说明；通过时不设置修改期限。

        Returns:
            通过验证的当前表单实例。

        Raises:
            ValueError: 退回时需要填写原因、检查通过时无需设置修改期限。
        """
        if self.result == 'return' and self.comment is None:
            raise ValueError('退回时需要填写原因')
        if self.result == 'pass' and self.special_revision_due_at is not None:
            raise ValueError('检查通过时无需设置修改期限')
        return self


class FinalCheck(BaseModel):
    """表示管理员对某一轮定稿作出的检查记录。

    Attributes:
        id: 记录的唯一编号。
        checked_version: 此次检查对应的定稿提交轮次。
        result: 本次提交、校验或检查所得的业务结果。
        comment: 管理员记录的检查意见和修改说明。
        checked_at: 管理员写入该轮定稿检查结果的时间。
    """
    id: str
    checked_version: int
    result: Literal['pass', 'return']
    comment: str | None
    checked_at: datetime


class FinalRecord(FinalContent):
    """表示已保存的当前论文定稿及其版本。

    Attributes:
        content_version: 当前定稿的提交轮次。
        submitted_at: 业务表单正式提交的时间。
        updated_at: 该记录最近一次保存的时间。
        special_revision_due_at: 退回后单独设置的定稿修改截止时间。
    """
    content_version: int
    submitted_at: datetime
    updated_at: datetime
    special_revision_due_at: datetime | None


class FinalResponse(BaseModel):
    """提供定稿详情、当前操作权限和检查历史。

    Attributes:
        paper_id: 目标论文的编号。
        paper_number: 分配给论文并对用户展示的编号。
        content: 用于存储或展示的当前内容。
        content_version: 当前定稿的提交轮次。
        status: 记录所处的业务状态。
        submitted_at: 业务表单正式提交的时间。
        due_at: 当前操作适用的截止时间。
        special_revision_due_at: 退回后单独设置的定稿修改截止时间。
        can_submit: 当前账号是否可以正式提交该表单。
        can_check: 当前管理员是否可以检查本轮定稿。
        lock_reason: 当前业务操作受限的说明，空值表示可操作。
        authors: 论文按署名顺序记录的作者。
        affiliations: 论文可供作者选择的署名单位。
        body_file: 用于预览或下载的正文字段及文件信息。
        attachments: 可供本次业务查看的补充附件。
        checks: 定稿各次检查及对应轮次的历史记录。
    """
    paper_id: str
    paper_number: str
    content: FinalContent
    content_version: int
    status: Literal['not_submitted', 'pending', 'passed', 'returned']
    submitted_at: datetime | None
    due_at: datetime
    special_revision_due_at: datetime | None
    can_submit: bool
    can_check: bool
    lock_reason: str | None
    authors: list[PaperAuthor]
    affiliations: list[PaperAffiliation]
    body_file: FileUploaded | None
    attachments: list[FileUploaded]
    checks: list[FinalCheck]
