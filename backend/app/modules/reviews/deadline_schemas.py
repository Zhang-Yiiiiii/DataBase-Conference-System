from datetime import datetime
from typing import Annotated
from pydantic import AwareDatetime, BaseModel, ConfigDict

ZonedTime = Annotated[datetime, AwareDatetime]


class PaperDeadlineUpdate(BaseModel):
    """完整提交四项例外值，空值表示沿用会议默认时间。"""
    model_config = ConfigDict(extra='forbid')
    special_rebuttal_due_at: ZonedTime | None = None
    special_reassessment_due_at: ZonedTime | None = None
    special_decision_publish_at: ZonedTime | None = None
    special_final_due_at: ZonedTime | None = None


class ReviewExtensionUpdate(PaperDeadlineUpdate):
    initial_review_due_at: ZonedTime


class EffectiveDeadlines(BaseModel):
    rebuttal_due_at: datetime
    reassessment_due_at: datetime
    decision_publish_at: datetime
    final_due_at: datetime


class DeadlineTask(BaseModel):
    id: str
    anonymous_code: str
    reviewer_name: str | None
    initial_review_due_at: datetime | None
    effective_due_at: datetime
    published_at: datetime | None
    submitted_at: datetime | None
    review_published_at: datetime | None


class PaperDeadlineState(BaseModel):
    paper_id: str
    conference_id: str
    paper_number: str
    stopped: bool
    decision_published_at: datetime | None
    review_starts_at: datetime
    initial_review_due_at: datetime
    rebuttal_starts_at: datetime
    defaults: EffectiveDeadlines
    overrides: PaperDeadlineUpdate
    effective: EffectiveDeadlines
    tasks: list[DeadlineTask]


class PaperDeadlineResponse(PaperDeadlineState):
    can_edit_review: bool
    can_edit_final: bool
