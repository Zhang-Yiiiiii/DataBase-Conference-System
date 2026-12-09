"""提供参会报名的请求和响应模型。"""

from datetime import date, datetime
from typing import Literal, Self
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

RegistrationStatus = Literal['active', 'cancelled']


class RegistrationForm(BaseModel):
    """报名时保存的联系方式快照，修改个人资料不会联动覆盖。

    Attributes:
        name: 展示在页面上的名称。
        email: 用户邮箱地址。
        phone: 联系电话。
        institution: 账号或论文署名使用的工作单位。
        department: 工作单位下的二级单位或部门。
        attendance_start_date: 参会者填写的到会日期。
        attendance_end_date: 参会者填写的离会日期。
        remarks: 参会者或管理员填写的补充说明。
    """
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
        """参会日期按起止顺序填写，会议范围在服务层检查。

        Returns:
            通过验证的当前表单实例。

        Raises:
            ValueError: 参会结束日期不能早于开始日期。
        """
        if self.attendance_start_date > self.attendance_end_date:
            raise ValueError('参会结束日期不能早于开始日期')
        return self


class ManagedRegistrationForm(RegistrationForm):
    """表示会议管理员代为修改的参会报名资料。

    Attributes:
        status: 记录所处的业务状态。
    """
    status: RegistrationStatus


class RegistrationRecord(RegistrationForm):
    """表示一位用户在指定会议的已保存报名记录。

    Attributes:
        conference_id: 目标会议的编号。
        user_id: 目标用户账号的编号。
        conference_name: 关联会议的展示名称。
        status: 记录所处的业务状态。
        created_at: 该记录首次建立的时间。
        updated_at: 该记录最近一次保存的时间。
        cancelled_at: 参会登记被取消的时间。
    """
    conference_id: str
    user_id: str
    conference_name: str
    status: RegistrationStatus
    created_at: datetime
    updated_at: datetime
    cancelled_at: datetime | None


class RegistrationDetail(BaseModel):
    """表示参会报名页展示的记录及当前操作条件。

    Attributes:
        conference_id: 目标会议的编号。
        conference_name: 关联会议的展示名称。
        state: 用于本次判断的业务状态和关联资料。
        record: 当前关联的业务记录，空值表示尚未建立。
        can_edit: 当前账号是否可以修改相应资料。
        lock_reason: 当前业务操作受限的说明，空值表示可操作。
        registration_opens_at: 会议开放参会报名的时间。
        registration_due_at: 会议关闭参会报名的时间。
        conference_start_date: 按北京时间计算的会议开始日期。
        conference_end_date: 按北京时间计算的会议结束日期。
    """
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
    """表示参会报名查询的当前页、总数和有效人数。

    Attributes:
        items: 当前页的业务记录。
        total: 符合查询条件的记录总数。
        active_count: 当前会议中有效参会报名的数量。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
    """
    items: list[RegistrationRecord]
    total: int
    active_count: int
    page: int
    page_size: int
