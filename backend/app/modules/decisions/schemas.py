from datetime import datetime
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field
from app.modules.reviews.discussion_schemas import DiscussionPaper
from app.modules.reviews.reassessment import ReassessmentForm


class DecisionForm(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    decision: Literal['accept','reject']
    reason: str = Field(min_length=1,max_length=10000)
    acknowledge_missing: bool = Field(default=False,strict=True)


class ExitForm(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    reason: str = Field(min_length=1,max_length=500)


class DecisionRecord(BaseModel):
    decision: Literal['accept','reject']
    reason: str
    confirmed_at: datetime
    published_at: datetime | None
    updated_at: datetime


class ReviewSummary(BaseModel):
    task_id: str
    anonymous_code: str
    initial_submitted: bool
    reassessment: ReassessmentForm | None
    updated_at: datetime | None


class DecisionContext(BaseModel):
    paper: DiscussionPaper
    eligibility: str
    reassessment_due_at: datetime
    decision_publish_at: datetime
    final_due_at: datetime
    exited_at: datetime | None
    exit_reason: str | None
    record: DecisionRecord | None
    reviews: list[ReviewSummary]


class DecisionResponse(BaseModel):
    paper_id: str
    paper_number: str
    decision: DecisionRecord | None
    reassessment_due_at: datetime
    decision_publish_at: datetime
    final_due_at: datetime
    expected_count: int
    completed_count: int
    missing_count: int
    reviews: list[ReviewSummary]
    can_confirm: bool
    can_exit: bool
    lock_reason: str | None
    exited_at: datetime | None
    exit_reason: str | None


class AuthorDecision(BaseModel):
    paper_id: str
    decision: DecisionRecord
    final_due_at: datetime
    exited_at: datetime | None
    exit_reason: str | None
