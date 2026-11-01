from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator
from typing import Literal


# 个人资料响应，包括只读邮箱和用于版本检查的更新时间
class ProfileResponse(BaseModel):
    id: str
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
    photo_file_id: str | None
    updated_at: datetime

# 允许编辑的资料字段，路由解析后直接交给服务层和仓储
class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")  # 禁止额外字段

    name: str
    phone: str
    gender: Literal["male", "female", "other", "undisclosed"] | None = None
    education: str | None = None
    professional_title: str | None = None
    institution: str | None = None
    department: str | None = None
    postal_code: str | None = None
    address: str | None = None
    homepage: str | None = None
    biography: str | None = None
    photo_file_id: str | None = None

    @field_validator('photo_file_id')
    @classmethod
    def check_photo_id(cls, value: str | None) -> str | None:
        """照片编号使用字符串传输，空值表示移除照片。"""
        if value is not None and (not value.isascii() or not value.isdecimal() or len(value) > 19 or not 1 <= int(value) <= 9223372036854775807):
            raise ValueError('照片文件编号不合法')
        return value

class UserOption(BaseModel):
    """选择会议管理员时展示的用户编号、邮箱和姓名。"""

    id: str
    email: str
    name: str | None 

class UserListResponse(BaseModel):
    """用户查询结果，items为当前页，total为符合条件的总人数。"""

    items: list[UserOption]

    total: int
    page: int
    page_size: int
