"""提供论文与审稿人分配的内部数据结构。"""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class MatchingPaper:
    """表示分配算法使用的论文资格、关键词及回避关系。

    Attributes:
        id: 记录的唯一编号。
        conference_id: 目标会议的编号。
        keywords: 用于展示或匹配的领域关键词。
        author_emails: 论文全部署名作者的邮箱。
        author_user_ids: 已关联到署名作者的用户编号。
        conflict_reviewer_ids: 须对该论文回避的审稿人编号。
        eligible: 论文当前是否具备送审资格。
    """
    id: int
    conference_id: int
    keywords: tuple[str, ...]
    author_emails: tuple[str, ...] = ()
    author_user_ids: frozenset[int] = field(default_factory=frozenset)
    conflict_reviewer_ids: frozenset[int] = field(default_factory=frozenset)
    eligible: bool = True


@dataclass(frozen=True)
class MatchingReviewer:
    """表示本会议审稿人的评审领域和可用任务容量。

    Attributes:
        id: 记录的唯一编号。
        conference_id: 目标会议的编号。
        email: 用户邮箱地址。
        keywords: 用于展示或匹配的领域关键词。
        capacity: 可接受的审稿任务上限。
    """
    id: int
    conference_id: int
    email: str
    keywords: tuple[str, ...]
    capacity: int


@dataclass(frozen=True)
class Assignment:
    """表示一篇论文和一位审稿人之间的指派关系。

    Attributes:
        paper_id: 目标论文的编号。
        reviewer_id: 负责评审的用户账号编号。
    """
    paper_id: int
    reviewer_id: int


@dataclass(frozen=True)
class AssignmentShortage:
    """表示单篇论文尚缺的审稿人数量及原因。

    Attributes:
        paper_id: 目标论文的编号。
        missing: 尚未分配的目标审稿人数。
        candidate_count: 可供自动匹配的候选审稿人数。
        reason: 产生当前业务状态或执行操作的具体原因。
    """
    paper_id: int
    missing: int
    candidate_count: int
    reason: str


@dataclass(frozen=True)
class MatchingResult:
    """表示生成方案的全部论文配对以及各篇论文缺额。

    Attributes:
        assignments: 为论文与审稿人形成的全部有效配对。
        shortages: 尚未达到计划人数的论文及对应缺额。
    """
    assignments: tuple[Assignment, ...]
    shortages: tuple[AssignmentShortage, ...]


@dataclass(frozen=True)
class StoredAssignment:
    """表示数据库中保存的一项评审分配任务。

    Attributes:
        id: 记录的唯一编号。
        paper_id: 目标论文的编号。
        reviewer_id: 负责评审的用户账号编号。
        anonymous_code: 对作者展示的匿名审稿人代号。
        assignment_source: 指派任务的来源，区分自动分配和人工分配。
        assignment_note: 管理员手动指定审稿人时填写的原因。
        published_at: 内容或业务结果首次发布的时间。
        historical: 该任务是否属于已删除、撤稿或退出的历史论文。
        paper_number: 分配给论文并对用户展示的编号。
        paper_title: 与当前记录关联的论文标题。
        reviewer_name: 审稿人的显示姓名。
        reviewer_email: 审稿人的账号邮箱。
        shared_keywords: 论文与对应审稿人的共同领域关键词。
        eligible_pair: 当前论文与审稿人的配对是否通过分配条件。
    """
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
    """表示评审分配界面显示的一篇论文及其送审资格。

    Attributes:
        id: 记录的唯一编号。
        paper_number: 分配给论文并对用户展示的编号。
        title: 页面列表中展示的标题。
        eligible: 论文当前是否具备送审资格。
    """
    id: int
    paper_number: str
    title: str
    eligible: bool


@dataclass(frozen=True)
class AssignmentSnapshot:
    """保存评审分配所需的论文、专家和已有任务。

    Attributes:
        papers: 本次业务操作涉及的论文资料或分配候选论文。
        reviewers: 本次分配或查询涉及的审稿人资料。
        tasks: 本次操作涉及的审稿任务记录。
        target: 每篇论文计划分配的审稿人数。
        plan_exists: 会议是否已有保存的分配方案。
        paper_labels: 供分配界面展示的论文标题和编号。
        can_generate: 当前是否已进入可生成分配方案的阶段。
    """
    papers: list[MatchingPaper]
    reviewers: list[MatchingReviewer]
    tasks: tuple[StoredAssignment, ...]
    target: int
    plan_exists: bool
    paper_labels: tuple[PlanPaper, ...] = ()
    can_generate: bool = False


@dataclass(frozen=True)
class AssignmentPlan:
    """管理端服务结果，任务已持久化，etag 供再次生成时检查。

    Attributes:
        conference_id: 目标会议的编号。
        target_review_count: 每篇论文计划安排的审稿人数。
        tasks: 本次操作涉及的审稿任务记录。
        shortages: 尚未达到计划人数的论文及对应缺额。
        etag: 与当前业务数据对应的编辑版本。
        papers: 本次业务操作涉及的论文资料或分配候选论文。
        can_generate: 当前是否已进入可生成分配方案的阶段。
        plan_exists: 会议是否已有保存的分配方案。
        reviewers: 本次分配或查询涉及的审稿人资料。
    """
    conference_id: int
    target_review_count: int
    tasks: tuple[StoredAssignment, ...]
    shortages: tuple[AssignmentShortage, ...]
    etag: str
    papers: tuple[PlanPaper, ...] = ()
    can_generate: bool = False
    plan_exists: bool = False
    reviewers: tuple[MatchingReviewer, ...] = ()
