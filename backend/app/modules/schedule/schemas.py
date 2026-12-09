"""提供会议日程的请求和响应模型。"""

from datetime import datetime
from typing import Literal, Self
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator
from app.modules.papers.schemas import FileId


class ScheduleForm(BaseModel):
    """表示管理员规划的活动时段、场地和关联报告。

    Attributes:
        event_type: 日程活动的业务类型。
        talk_id: 目标主题报告的编号。
        name: 展示在页面上的名称。
        starts_at: 本条记录对应活动或业务窗口的开始时间。
        ends_at: 本条记录对应活动或业务窗口的结束时间。
        location: 日程活动安排的地点。
        is_published: 该条内容是否已对外发布。
    """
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
        """普通活动填写名称，报告选择已有报告；时间必须有正长度。

        Returns:
            通过验证的当前表单实例。

        Raises:
            ValueError: 结束时间必须晚于开始时间、报告活动只填写报告编号、普通活动只填写活动名称。
        """
        if self.starts_at >= self.ends_at:
            raise ValueError('结束时间必须晚于开始时间')
        if self.event_type == 'talk' and (self.talk_id is None or self.name is not None):
            raise ValueError('报告活动只填写报告编号')
        if self.event_type == 'activity' and (self.name is None or self.talk_id is not None):
            raise ValueError('普通活动只填写活动名称')
        return self


class TalkOption(BaseModel):
    """表示管理员安排会议日程时可选的一项主题报告。

    Attributes:
        id: 记录的唯一编号。
        title: 页面列表中展示的标题。
        speaker_id: 担任主题报告主讲人的账号编号。
        speaker_name: 负责该报告的主讲人姓名。
        topic_name: 主题报告所属专题的名称。
        can_publish: 当前活动是否符合公开发布条件。
    """
    id: str
    title: str
    speaker_id: str
    speaker_name: str
    topic_name: str
    can_publish: bool


class ScheduleEvent(ScheduleForm):
    """表示管理端显示的一项日程活动及其编辑版本。

    Attributes:
        id: 记录的唯一编号。
        title: 页面列表中展示的标题。
        speaker_id: 担任主题报告主讲人的账号编号。
        speaker_name: 负责该报告的主讲人姓名。
        publicly_visible: 报告是否满足门户公开条件。
        etag: 与当前业务数据对应的编辑版本。
    """
    id: str
    title: str
    speaker_id: str | None
    speaker_name: str | None
    publicly_visible: bool
    etag: str = ''


class ScheduleList(BaseModel):
    """表示当前会议的日程活动及可选择的报告。

    Attributes:
        items: 当前页的业务记录。
        talks: 相关会议或专题下的主题报告。
        conference_starts_at: 所属会议整体活动时间的开始值。
        conference_ends_at: 所属会议整体活动时间的结束值。
    """
    items: list[ScheduleEvent]
    talks: list[TalkOption]
    conference_starts_at: datetime | None
    conference_ends_at: datetime | None


class PublicEvent(BaseModel):
    """表示公开门户中可浏览的一项会议日程活动。

    Attributes:
        id: 记录的唯一编号。
        title: 页面列表中展示的标题。
        event_type: 日程活动的业务类型。
        speaker_name: 负责该报告的主讲人姓名。
        starts_at: 本条记录对应活动或业务窗口的开始时间。
        ends_at: 本条记录对应活动或业务窗口的结束时间。
        location: 日程活动安排的地点。
    """
    id: str
    title: str
    event_type: Literal['talk', 'activity']
    speaker_name: str | None
    starts_at: datetime
    ends_at: datetime
    location: str
