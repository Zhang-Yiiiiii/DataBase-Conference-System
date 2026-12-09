"""提供会议专题与报告的请求和响应模型。"""

from datetime import datetime
from typing import Self
from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.modules.papers.schemas import FileId
from app.modules.reviewers.schemas import ReviewerImportData
from app.core.constants import MAX_INT32


class GuestCreate(ReviewerImportData):
    """新嘉宾可关联管理员上传的照片，已有账号通过资料编辑入口修改。

    Attributes:
        photo_file_id: 用户或专家照片对应的文件编号。
    """
    photo_file_id: FileId | None = None


class TopicForm(BaseModel):
    """表示管理员创建或修改专题时填写的报告计划。

    Attributes:
        name: 展示在页面上的名称。
        description: 对当前条目的说明文字。
        planned_talk_count: 会议管理员为专题计划安排的报告数。
        is_published: 该条内容是否已对外发布。
    """
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=50000)
    planned_talk_count: int = Field(default=0, ge=0, le=MAX_INT32, strict=True)
    is_published: bool = Field(default=False, strict=True)


class Topic(TopicForm):
    """表示本会议专题的展示信息和报告统计。

    Attributes:
        id: 记录的唯一编号。
        actual_talk_count: 已经关联该专题的实际报告数。
        updated_at: 该记录最近一次保存的时间。
        etag: 与当前业务数据对应的编辑版本。
    """
    id: str
    actual_talk_count: int
    updated_at: datetime
    etag: str = ''


class TalkForm(BaseModel):
    """表示管理员安排的主题报告、嘉宾和讲稿信息。

    Attributes:
        topic_id: 目标会议专题的编号。
        speaker_id: 担任主题报告主讲人的账号编号。
        title: 页面列表中展示的标题。
        description: 对当前条目的说明文字。
        slides_file_id: 主题报告关联的讲稿文件编号。
        slides_public: 讲稿是否允许公开下载。
        is_published: 该条内容是否已对外发布。
    """
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    topic_id: FileId
    speaker_id: FileId
    title: str = Field(min_length=1, max_length=500)
    description: str | None = Field(default=None, min_length=1, max_length=50000)
    slides_file_id: FileId | None = None
    slides_public: bool = Field(default=False, strict=True)
    is_published: bool = Field(default=False, strict=True)

    @model_validator(mode='after')
    def slides_required(self) -> Self:
        """校验公开发布讲稿的主题报告是否已关联文件。

        Returns:
            通过验证的当前表单实例。

        Raises:
            ValueError: 公开讲稿前请先上传文件。
        """
        if self.slides_public and self.slides_file_id is None:
            raise ValueError('公开讲稿前请先上传文件')
        return self


class Talk(TalkForm):
    """表示一项主题报告及其专题、讲稿和公开状态。

    Attributes:
        id: 记录的唯一编号。
        topic_name: 主题报告所属专题的名称。
        speaker_name: 负责该报告的主讲人姓名。
        slides_name: 讲稿的页面展示文件名。
        updated_at: 该记录最近一次保存的时间。
        publicly_visible: 报告是否满足门户公开条件。
        schedule_id: 主题报告所关联的日程活动编号。
        etag: 与当前业务数据对应的编辑版本。
    """
    id: str
    topic_name: str
    speaker_name: str | None
    slides_name: str | None
    updated_at: datetime
    publicly_visible: bool
    schedule_id: str | None
    etag: str = ''


class Guest(BaseModel):
    """表示报告嘉宾的会议身份及个人资料。

    Attributes:
        user_id: 目标用户账号的编号。
        email: 用户邮箱地址。
        name: 展示在页面上的名称。
        gender: 用户资料中填写的性别选项。
        institution: 账号或论文署名使用的工作单位。
        department: 工作单位下的二级单位或部门。
        address: 用于通信的联系地址。
        postal_code: 用于通信或署名单位的邮政编码。
        homepage: 账号本人填写的个人主页链接。
        biography: 会议成员或专家的简要介绍。
        photo_file_id: 用户或专家照片对应的文件编号。
        talk_count: 当前嘉宾关联的主题报告数量。
        joined_at: 账号加入当前会议身份的时间。
    """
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
    """表示添加嘉宾后得到的资料及账号创建结果。

    Attributes:
        guest: 报告嘉宾的账号资料和会议身份。
        account_created: 本次操作是否新建用户账号。
        membership_created: 本次操作是否新增会议身份。
    """
    guest: Guest
    account_created: bool
    membership_created: bool


class GuestPage(BaseModel):
    """表示会议嘉宾查询的当前页及匹配总数。

    Attributes:
        items: 当前页的业务记录。
        total: 符合查询条件的记录总数。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
    """
    items: list[Guest]
    total: int
    page: int
    page_size: int


class PublicTalk(BaseModel):
    """表示访客可以查看的已发布主题报告。

    Attributes:
        id: 记录的唯一编号。
        topic_id: 目标会议专题的编号。
        topic_name: 主题报告所属专题的名称。
        title: 页面列表中展示的标题。
        description: 对当前条目的说明文字。
        speaker_name: 负责该报告的主讲人姓名。
        institution: 账号或论文署名使用的工作单位。
        department: 工作单位下的二级单位或部门。
        biography: 会议成员或专家的简要介绍。
        homepage: 账号本人填写的个人主页链接。
        photo_file_id: 用户或专家照片对应的文件编号。
        slides_file_id: 主题报告关联的讲稿文件编号。
        slides_name: 讲稿的页面展示文件名。
    """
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
    """表示公开门户上展示的会议专题及其报告数量。

    Attributes:
        id: 记录的唯一编号。
        name: 展示在页面上的名称。
        description: 对当前条目的说明文字。
    """
    id: str
    name: str
    description: str | None


class GuestConference(BaseModel):
    """表示当前账号担任报告嘉宾的会议及审稿身份。

    Attributes:
        conference_id: 目标会议的编号。
        conference_name: 关联会议的展示名称。
        is_reviewer: 该账号是否同时是当前会议的审稿人。
    """
    conference_id: str
    conference_name: str
    is_reviewer: bool = False
