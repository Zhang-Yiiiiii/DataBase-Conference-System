from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.modules.reviews.initial_schemas import InitialReviewForm


class DiscussionPaper(BaseModel):
    id: int
    conference_id: int
    submitter_id: int
    paper_number: str
    email: str
    starts_at: datetime
    due_at: datetime
    target_count: int
    stopped: bool


class SharedReview(BaseModel):
    task_id: str
    anonymous_code: str
    form: InitialReviewForm
    submitted_at: datetime
    published_at: datetime | None


class PaperReviews(BaseModel):
    paper_id: str
    paper_number: str
    starts_at: datetime
    due_at: datetime
    received_count: int
    expected_count: int
    items: list[SharedReview]


class ReplyCreate(BaseModel):
    model_config = ConfigDict(extra='forbid')
    content: str = Field(min_length=1, max_length=5000)

    @field_validator('content')
    @classmethod
    def clean_content(cls, value: str) -> str:
        """回复不能为空白，保留正文换行。"""
        value = value.strip()
        if not value:
            raise ValueError('请填写回复内容')
        return value


class ReplyItem(BaseModel):
    id: str
    content: str
    created_at: datetime
    role: Literal['author', 'reviewer']


class DiscussionResponse(BaseModel):
    review: SharedReview
    due_at: datetime
    can_reply: bool
    lock_reason: str | None
    items: list[ReplyItem]
    total: int
    page: int
    page_size: int
