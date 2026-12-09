"""提供论文评审的请求和响应模型。"""

from datetime import datetime
from pydantic import BaseModel


class ReviewTaskItem(BaseModel):
    """表示审稿工作台可见的一项已开放评审任务。

    Attributes:
        id: 记录的唯一编号。
        conference_id: 目标会议的编号。
        conference_name: 关联会议的展示名称。
        paper_number: 分配给论文并对用户展示的编号。
        title_zh: 论文的中文标题。
        title_en: 论文的英文标题。
        anonymous_code: 对作者展示的匿名审稿人代号。
        due_at: 当前操作适用的截止时间。
        stopped: 任务或论文是否已停止参与后续评审。
        review_status: 审稿任务的初审填写或提交状态。
        reassessment_submitted: 当前任务是否已经提交复评建议。
    """
    id: str
    conference_id: str
    conference_name: str
    paper_number: str
    title_zh: str
    title_en: str
    anonymous_code: str
    due_at: datetime
    stopped: bool
    review_status: str
    reassessment_submitted: bool


class ReviewTaskPage(BaseModel):
    """表示当前审稿人的任务分页及任务总数。

    Attributes:
        items: 当前页的业务记录。
        total: 符合查询条件的记录总数。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
    """
    items: list[ReviewTaskItem]
    total: int
    page: int
    page_size: int


class ReviewFile(BaseModel):
    """表示审稿人通过匿名任务入口可查看的稿件文件。

    Attributes:
        id: 记录的唯一编号。
        file_type: 经过校验的实际文件类型。
        size_bytes: 文件长度，以字节为单位。
        name: 展示在页面上的名称。
    """
    id: str
    file_type: str
    size_bytes: int
    name: str


class ReviewKeyword(BaseModel):
    """表示审稿人可查看的一组论文双语关键词。

    Attributes:
        keyword_zh: 领域关键词的中文表示。
        keyword_en: 领域关键词的英文表示。
    """
    keyword_zh: str
    keyword_en: str


class ReviewPaper(BaseModel):
    """表示审稿人可查看的匿名原稿、摘要和文件。

    Attributes:
        task: 与本次操作有关的审稿任务资料。
        paper_type: 论文在投稿和评审中使用的类型。
        abstract_zh: 论文的中文摘要。
        abstract_en: 论文的英文摘要。
        keywords: 用于展示或匹配的领域关键词。
        body: 正文文件或待发送的邮件正文。
        attachments: 可供本次业务查看的补充附件。
    """
    task: ReviewTaskItem
    paper_type: str
    abstract_zh: str
    abstract_en: str
    keywords: list[ReviewKeyword]
    body: ReviewFile
    attachments: list[ReviewFile]
