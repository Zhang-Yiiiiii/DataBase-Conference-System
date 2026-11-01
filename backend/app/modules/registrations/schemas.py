from datetime import date, datetime
from typing import Literal, Self
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

RegistrationStatus = Literal['active', 'cancelled']


class RegistrationForm(BaseModel):
    """报名时保存的联系方式快照，修改个人资料不会联动覆盖。"""
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr = Field(max_length=254)
    phone: str = Field(min_length=1, max_length=32)
    institution: str = Field(min_length=1, max_length=200)
    department: str = Field(min_length=1, max_length=200)
    attendance_start_date: date
    attendance_end_date: date
    remarks: str | None = Field(default=None, min_length=1, max_length=2000)

    @model_validator(mode='after')
    def date_order(self) -> Self:
        """参会日期按起止顺序填写，会议范围在服务层检查。"""
        if self.attendance_start_date > self.attendance_end_date:
            raise ValueError('参会结束日期不能早于开始日期')
        return self


class ManagedRegistrationForm(RegistrationForm):
    status: RegistrationStatus


class RegistrationRecord(RegistrationForm):
    conference_id: str
    user_id: str
    conference_name: str
    status: RegistrationStatus
    created_at: datetime
    updated_at: datetime
    cancelled_at: datetime | None


class RegistrationDetail(BaseModel):
    conference_id: str
    conference_name: str
    state: Literal['not_registered', 'active', 'cancelled']
    record: RegistrationRecord | None
    can_edit: bool
    lock_reason: str | None
    registration_opens_at: datetime | None
    registration_due_at: datetime | None
    conference_start_date: date | None
    conference_end_date: date | None


class RegistrationPage(BaseModel):
    items: list[RegistrationRecord]
    total: int
    active_count: int
    page: int
    page_size: int
