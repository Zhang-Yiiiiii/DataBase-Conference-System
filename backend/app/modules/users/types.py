from datetime import datetime
from typing import TypedDict


class ProfileFields(TypedDict):
    email: str
    name: str | None
    gender: str | None
    education: str | None
    professional_title: str | None
    phone: str | None
    institution: str | None
    department: str | None
    postal_code: str | None
    address: str | None
    homepage: str | None
    biography: str | None
    updated_at: datetime


class ProfileRecord(ProfileFields):
    # 数据库中的编号是整数
    id: int
    photo_file_id: int | None


class ProfileData(ProfileFields):
    # 返回前端时，编号转成字符串
    id: str
    photo_file_id: str | None
