"""提供个人资料管理的请求和响应模型。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator
from typing import Literal
from app.core.constants import MAX_BIGINT


# 个人资料响应，包括只读邮箱和用于版本检查的更新时间
class ProfileResponse(BaseModel):
    """表示用户可以查看的个人资料及头像引用。

    Attributes:
        id: 记录的唯一编号。
        email: 用户邮箱地址。
        name: 展示在页面上的名称。
        gender: 用户资料中填写的性别选项。
        education: 账号个人资料中填写的学历。
        professional_title: 账号个人资料中填写的职称。
        phone: 联系电话。
        institution: 账号或论文署名使用的工作单位。
        department: 工作单位下的二级单位或部门。
        postal_code: 用于通信或署名单位的邮政编码。
        address: 用于通信的联系地址。
        homepage: 账号本人填写的个人主页链接。
        biography: 会议成员或专家的简要介绍。
        photo_file_id: 用户或专家照片对应的文件编号。
        updated_at: 该记录最近一次保存的时间。
    """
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
    """表示用户提交的个人资料修改表单。

    Attributes:
        name: 展示在页面上的名称。
        phone: 联系电话。
        gender: 用户资料中填写的性别选项。
        education: 账号个人资料中填写的学历。
        professional_title: 账号个人资料中填写的职称。
        institution: 账号或论文署名使用的工作单位。
        department: 工作单位下的二级单位或部门。
        postal_code: 用于通信或署名单位的邮政编码。
        address: 用于通信的联系地址。
        homepage: 账号本人填写的个人主页链接。
        biography: 会议成员或专家的简要介绍。
        photo_file_id: 用户或专家照片对应的文件编号。
    """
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
        """照片编号使用字符串传输，空值表示移除照片。

        Args:
            value: 待校验或清洗的输入值。

        Returns:
            可用于关联的照片编号，或表示移除照片的 None。

        Raises:
            ValueError: 照片文件编号不合法。
        """
        if value is not None and (not value.isascii() or not value.isdecimal() or len(value) > 19 or not 1 <= int(value) <= MAX_BIGINT):
            raise ValueError('照片文件编号不合法')
        return value

class UserOption(BaseModel):
    """选择会议管理员时展示的用户编号、邮箱和姓名。

    Attributes:
        id: 记录的唯一编号。
        email: 用户邮箱地址。
        name: 展示在页面上的名称。
    """

    id: str
    email: str
    name: str | None 

class UserListResponse(BaseModel):
    """用户查询结果，items 为当前页，total 为符合条件的总人数。

    Attributes:
        items: 当前页的业务记录。
        total: 符合查询条件的记录总数。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
    """

    items: list[UserOption]

    total: int
    page: int
    page_size: int
