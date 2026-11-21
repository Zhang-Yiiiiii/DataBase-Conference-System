from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class MatchingPaper:
    """服务层提供的论文快照，eligible已包含截止资格及删除、撤稿、退出检查。"""
    id: int
    conference_id: int
    keywords: tuple[str, ...]
    author_emails: tuple[str, ...] = ()
    author_user_ids: frozenset[int] = field(default_factory=frozenset)
    conflict_reviewer_ids: frozenset[int] = field(default_factory=frozenset)
    eligible: bool = True


@dataclass(frozen=True)
class MatchingReviewer:
    """本会议审稿人资料，capacity表示总容量；已有任务通过fixed传入。"""
    id: int
    conference_id: int
    email: str
    keywords: tuple[str, ...]
    capacity: int


@dataclass(frozen=True)
class Assignment:
    paper_id: int
    reviewer_id: int


@dataclass(frozen=True)
class AssignmentShortage:
    paper_id: int
    missing: int
    candidate_count: int
    reason: str


@dataclass(frozen=True)
class MatchingResult:
    """assignments包含原固定任务和新增建议；不保存数据库，也不发布任务。"""
    assignments: tuple[Assignment, ...]
    shortages: tuple[AssignmentShortage, ...]


@dataclass(frozen=True)
class StoredAssignment:
    id: int
    paper_id: int
    reviewer_id: int
    anonymous_code: str
    assignment_source: str
    assignment_note: str | None
    published_at: datetime | None
    historical: bool = False
    paper_number: str = ''
    paper_title: str = ''
    reviewer_name: str | None = None
    reviewer_email: str = ''
    shared_keywords: tuple[str, ...] = ()
    eligible_pair: bool = False


@dataclass(frozen=True)
class PlanPaper:
    id: int
    paper_number: str
    title: str
    eligible: bool


@dataclass(frozen=True)
class AssignmentSnapshot:
    papers: list[MatchingPaper]
    reviewers: list[MatchingReviewer]
    tasks: tuple[StoredAssignment, ...]
    target: int
    plan_exists: bool
    paper_labels: tuple[PlanPaper, ...] = ()
    can_generate: bool = False


@dataclass(frozen=True)
class AssignmentPlan:
    """管理端服务结果，任务已持久化，etag供再次生成时检查。"""
    conference_id: int
    target_review_count: int
    tasks: tuple[StoredAssignment, ...]
    shortages: tuple[AssignmentShortage, ...]
    etag: str
    papers: tuple[PlanPaper, ...] = ()
    can_generate: bool = False
    plan_exists: bool = False
    reviewers: tuple[MatchingReviewer, ...] = ()
