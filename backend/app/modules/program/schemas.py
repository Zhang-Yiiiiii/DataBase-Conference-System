from datetime import datetime
from typing import Self
from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.modules.papers.schemas import FileId
from app.modules.reviewers.schemas import ReviewerImportData


class GuestCreate(ReviewerImportData):
    """新嘉宾可关联管理员上传的照片，已有账号通过资料编辑入口修改。"""
    photo_file_id: FileId | None = None


class TopicForm(BaseModel):
    model_config = ConfigDict(extra='forbid',str_strip_whitespace=True)
    name: str = Field(min_length=1,max_length=200)
    description: str | None = Field(default=None,min_length=1,max_length=50000)
    planned_talk_count: int = Field(default=0,ge=0,le=2147483647,strict=True)
    is_published: bool = Field(default=False,strict=True)


class Topic(TopicForm):
    id: str
    actual_talk_count: int
    updated_at: datetime
    etag: str = ''


class TalkForm(BaseModel):
    model_config = ConfigDict(extra='forbid',str_strip_whitespace=True)
    topic_id: FileId
    speaker_id: FileId
    title: str = Field(min_length=1,max_length=500)
    description: str | None = Field(default=None,min_length=1,max_length=50000)
    slides_file_id: FileId | None = None
    slides_public: bool = Field(default=False,strict=True)
    is_published: bool = Field(default=False,strict=True)

    @model_validator(mode='after')
    def slides_required(self) -> Self:
        """公开讲稿必须先关联文件。"""
        if self.slides_public and self.slides_file_id is None:
            raise ValueError('公开讲稿前请先上传文件')
        return self


class Talk(TalkForm):
    id: str
    topic_name: str
    speaker_name: str | None
    slides_name: str | None
    updated_at: datetime
    publicly_visible: bool
    schedule_id: str | None
    etag: str = ''


class Guest(BaseModel):
    user_id: str
    email: str
    name: str | None
    gender: str | None
    institution: str | None
    department: str | None
    address: str | None
    postal_code: str | None
    homepage: str | None
    biography: str | None
    photo_file_id: str | None
    talk_count: int
    joined_at: datetime


class GuestAdded(BaseModel):
    guest: Guest
    account_created: bool
    membership_created: bool


class GuestPage(BaseModel):
    items: list[Guest]
    total: int
    page: int
    page_size: int


class PublicTalk(BaseModel):
    id: str
    topic_id: str
    topic_name: str
    title: str
    description: str | None
    speaker_name: str | None
    institution: str | None
    department: str | None
    biography: str | None
    homepage: str | None
    photo_file_id: str | None
    slides_file_id: str | None
    slides_name: str | None


class PublicTopic(BaseModel):
    id: str
    name: str
    description: str | None


class GuestConference(BaseModel):
    conference_id: str
    conference_name: str
    is_reviewer: bool = False
