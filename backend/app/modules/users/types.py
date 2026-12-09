"""提供个人资料管理的内部数据结构。"""

from datetime import datetime
from typing import TypedDict


class ProfileFields(TypedDict):
    """保存用户个人资料相关的字段。

    Attributes:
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
        updated_at: 该记录最近一次保存的时间。
    """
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
    """表示数据库读取的用户资料及其对应的更新时间。

    Attributes:
        id: 记录的唯一编号。
        photo_file_id: 用户或专家照片对应的文件编号。
    """
    id: int
    photo_file_id: int | None


class ProfileData(ProfileFields):
    # 返回前端时，编号转成字符串
    """表示已校验并可保存的用户个人资料。

    Attributes:
        id: 记录的唯一编号。
        photo_file_id: 用户或专家照片对应的文件编号。
    """
    id: str
    photo_file_id: str | None
