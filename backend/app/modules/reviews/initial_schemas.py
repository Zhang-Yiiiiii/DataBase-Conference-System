from datetime import datetime
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

ThreeOptions = Annotated[int, Field(strict=True, ge=1, le=3)]
FourOptions = Annotated[int, Field(strict=True, ge=1, le=4)]
Recommendation = Literal['strong_accept', 'accept', 'weak_accept', 'weak_reject', 'reject', 'strong_reject']


class InitialReviewForm(BaseModel):
    """暂存允许缺项，正式提交的完整性由服务层检查。"""
    model_config = ConfigDict(extra='forbid')
    topic_conformity: ThreeOptions | None = None
    topic_coverage: ThreeOptions | None = None
    innovation: FourOptions | None = None
    integrality: FourOptions | None = None
    literary_presentation: FourOptions | None = None
    technical_depth: FourOptions | None = None
    presentation_english: ThreeOptions | None = None
    overall_organization: ThreeOptions | None = None
    recommendation: Recommendation | None = None
    comments: str | None = Field(default=None, max_length=20000)
    reject_quality: bool = Field(default=False, strict=True)
    reject_rewrite: bool = Field(default=False, strict=True)
    reject_topic: bool = Field(default=False, strict=True)

    @field_validator('comments')
    @classmethod
    def clean_comments(cls, value: str | None) -> str | None:
        """去除首尾空白，空意见按未填写处理。"""
        return value.strip() or None if value is not None else None


class InitialReviewRecord(InitialReviewForm):
    task_id: int
    submitted_at: datetime | None
    published_at: datetime | None
    updated_at: datetime


class InitialReviewContext(BaseModel):
    task_id: int
    conference_id: int
    paper_id: int
    reviewer_id: int
    task_published_at: datetime | None
    starts_at: datetime
    due_at: datetime
    stopped: bool


class InitialReviewResponse(BaseModel):
    task_id: str
    form: InitialReviewForm
    status: Literal['not_started', 'draft', 'submitted']
    submitted_at: datetime | None
    published_at: datetime | None
    due_at: datetime
    can_edit: bool
    lock_reason: str | None
