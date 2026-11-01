from datetime import datetime
from typing import Literal, Self
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator
from app.modules.papers.schemas import FileId


class ScheduleForm(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    event_type: Literal['talk', 'activity']
    talk_id: FileId | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    location: str = Field(min_length=1, max_length=200)
    is_published: bool = Field(default=False, strict=True)

    @model_validator(mode='after')
    def valid_event(self) -> Self:
        """普通活动填写名称，报告选择已有报告；时间必须有正长度。"""
        if self.starts_at >= self.ends_at:
            raise ValueError('结束时间必须晚于开始时间')
        if self.event_type == 'talk' and (self.talk_id is None or self.name is not None):
            raise ValueError('报告活动只填写报告编号')
        if self.event_type == 'activity' and (self.name is None or self.talk_id is not None):
            raise ValueError('普通活动只填写活动名称')
        return self


class TalkOption(BaseModel):
    id: str
    title: str
    speaker_id: str
    speaker_name: str
    topic_name: str
    can_publish: bool


class ScheduleEvent(ScheduleForm):
    id: str
    title: str
    speaker_id: str | None
    speaker_name: str | None
    publicly_visible: bool
    etag: str = ''


class ScheduleList(BaseModel):
    items: list[ScheduleEvent]
    talks: list[TalkOption]
    conference_starts_at: datetime | None
    conference_ends_at: datetime | None


class PublicEvent(BaseModel):
    id: str
    title: str
    event_type: Literal['talk', 'activity']
    speaker_name: str | None
    starts_at: datetime
    ends_at: datetime
    location: str
