from datetime import datetime
from pydantic import BaseModel


class ReviewTaskItem(BaseModel):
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
    items: list[ReviewTaskItem]
    total: int
    page: int
    page_size: int


class ReviewFile(BaseModel):
    id: str
    file_type: str
    size_bytes: int
    name: str


class ReviewKeyword(BaseModel):
    keyword_zh: str
    keyword_en: str


class ReviewPaper(BaseModel):
    task: ReviewTaskItem
    paper_type: str
    abstract_zh: str
    abstract_en: str
    keywords: list[ReviewKeyword]
    body: ReviewFile
    attachments: list[ReviewFile]
