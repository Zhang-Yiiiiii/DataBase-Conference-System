from datetime import datetime
from typing import Literal, Self
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator
from app.modules.papers.schemas import FileId, PaperAuthor, PaperAffiliation
from app.modules.files.schemas import FileUploaded


class FinalContent(BaseModel):
    """定稿可编辑内容，署名及单位直接沿用锁定的原稿。"""
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title_zh: str = Field(min_length=1, max_length=500)
    title_en: str = Field(min_length=1, max_length=500)
    abstract_zh: str = Field(min_length=1, max_length=10000)
    abstract_en: str = Field(min_length=1, max_length=10000)
    body_file_id: FileId | None = None
    attachment_file_ids: list[FileId] = Field(default_factory=list, max_length=5)

    @model_validator(mode='after')
    def unique_files(self) -> Self:
        """正文与附件分开选择，同一附件只提交一次。"""
        ids = self.attachment_file_ids
        if len(ids) != len(set(ids)) or self.body_file_id in ids:
            raise ValueError('正文与补充材料编号不能重复')
        return self


class FinalSubmit(FinalContent):
    body_file_id: FileId
    expected_version: int = Field(ge=0, le=2147483646, strict=True)


class FinalCheckInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    expected_version: int = Field(ge=1, le=2147483647, strict=True)
    result: Literal['pass', 'return']
    comment: str | None = Field(default=None, min_length=1, max_length=10000)
    special_revision_due_at: AwareDatetime | None = None

    @model_validator(mode='after')
    def check_return(self) -> Self:
        """退回需要说明；通过时不设置修改期限。"""
        if self.result == 'return' and self.comment is None:
            raise ValueError('退回时需要填写原因')
        if self.result == 'pass' and self.special_revision_due_at is not None:
            raise ValueError('检查通过时无需设置修改期限')
        return self


class FinalCheck(BaseModel):
    id: str
    checked_version: int
    result: Literal['pass', 'return']
    comment: str | None
    checked_at: datetime


class FinalRecord(FinalContent):
    content_version: int
    submitted_at: datetime
    updated_at: datetime
    special_revision_due_at: datetime | None


class FinalResponse(BaseModel):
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
