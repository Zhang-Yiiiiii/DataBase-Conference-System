"""提供论文与审稿人分配的请求和响应模型。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.assignments.types import AssignmentPlan
from app.core.constants import MAX_BIGINT


class GeneratePlanRequest(BaseModel):
    """生成使用当前会议配置，不从前端接收任务、权限或容量数据。"""

    model_config = ConfigDict(extra='forbid')


class ManualAssignmentRequest(BaseModel):
    """人工选择必须填写原因，账号身份由服务端检查。

    Attributes:
        paper_id: 目标论文的编号。
        reviewer_id: 负责评审的用户账号编号。
        assignment_note: 管理员手动指定审稿人时填写的原因。
    """

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    paper_id: int = Field(ge=1, le=MAX_BIGINT)
    reviewer_id: int = Field(ge=1, le=MAX_BIGINT)
    assignment_note: str = Field(min_length=1, max_length=500)


class AssignmentPaperOption(BaseModel):
    """表示管理员在分配方案中可选择的一篇送审论文。

    Attributes:
        id: 记录的唯一编号。
        paper_number: 分配给论文并对用户展示的编号。
        title: 页面列表中展示的标题。
    """
    id: str
    paper_number: str
    title: str


class AssignmentReviewerOption(BaseModel):
    """表示分配方案可选审稿人的领域及当前容量。

    Attributes:
        id: 记录的唯一编号。
        email: 用户邮箱地址。
        capacity: 可接受的审稿任务上限。
        assigned_count: 当前实际占用该审稿人容量的任务数。
        keywords: 用于展示或匹配的领域关键词。
    """
    id: str
    email: str
    capacity: int
    assigned_count: int
    keywords: list[str]


class PlanTaskResponse(BaseModel):
    """表示分配方案中的任务、来源与论文匹配依据。

    Attributes:
        id: 记录的唯一编号。
        paper_id: 目标论文的编号。
        reviewer_id: 负责评审的用户账号编号。
        paper_number: 分配给论文并对用户展示的编号。
        paper_title: 与当前记录关联的论文标题。
        reviewer_name: 审稿人的显示姓名。
        reviewer_email: 审稿人的账号邮箱。
        anonymous_code: 对作者展示的匿名审稿人代号。
        assignment_source: 指派任务的来源，区分自动分配和人工分配。
        published_at: 内容或业务结果首次发布的时间。
        shared_keywords: 论文与对应审稿人的共同领域关键词。
        eligible_pair: 当前论文与审稿人的配对是否通过分配条件。
        historical: 该任务是否属于已删除、撤稿或退出的历史论文。
        assignment_note: 管理员手动指定审稿人时填写的原因。
    """
    id: str
    paper_id: str
    reviewer_id: str
    paper_number: str
    paper_title: str
    reviewer_name: str | None
    reviewer_email: str
    anonymous_code: str
    assignment_source: str
    published_at: datetime | None
    shared_keywords: tuple[str, ...]
    eligible_pair: bool
    historical: bool
    assignment_note: str | None


class PlanShortageResponse(BaseModel):
    """表示分配方案里一篇论文仍缺少的评审人数。

    Attributes:
        paper_id: 目标论文的编号。
        paper_number: 分配给论文并对用户展示的编号。
        paper_title: 与当前记录关联的论文标题。
        missing: 尚未分配的目标审稿人数。
        candidate_count: 可供自动匹配的候选审稿人数。
        reason: 产生当前业务状态或执行操作的具体原因。
    """
    paper_id: str
    paper_number: str
    paper_title: str
    missing: int
    candidate_count: int
    reason: str


class AssignmentPlanResponse(BaseModel):
    """表示会议评审分配方案、待选项和缺额诊断。

    Attributes:
        conference_id: 目标会议的编号。
        target_review_count: 每篇论文计划安排的审稿人数。
        eligible_paper_count: 当前会议具备送审资格的论文数量。
        can_generate: 当前是否已进入可生成分配方案的阶段。
        plan_exists: 会议是否已有保存的分配方案。
        tasks: 本次操作涉及的审稿任务记录。
        shortages: 尚未达到计划人数的论文及对应缺额。
        papers: 本次业务操作涉及的论文资料或分配候选论文。
        reviewers: 本次分配或查询涉及的审稿人资料。
        warnings: 需要管理员关注的缺额或校验提示。
    """
    conference_id: str
    target_review_count: int
    eligible_paper_count: int
    can_generate: bool
    plan_exists: bool
    tasks: list[PlanTaskResponse]
    shortages: list[PlanShortageResponse]
    papers: list[AssignmentPaperOption]
    reviewers: list[AssignmentReviewerOption]
    warnings: list[str]

    @classmethod
    def from_plan(cls, plan: AssignmentPlan) -> 'AssignmentPlanResponse':
        """内部整数编号转为字符串，管理端显示名称，不返回算法内部快照。

        Args:
            plan: 本次读取或保存的整体分配方案。

        Returns:
            供界面展示的业务详情和当前可执行的操作。
        """
        # 建立论文索引，便于组装缺额明细与提醒文案
        papers = {paper.id: paper for paper in plan.papers}

        # 仅将具备送审资格的论文作为人工分配可选项返回
        paper_options = [
            AssignmentPaperOption(
                id=str(paper.id),
                paper_number=paper.paper_number,
                title=paper.title,
            )
            for paper in plan.papers
            if paper.eligible
        ]

        # 统计每位审稿人当前有效（非历史）任务数，供管理端核对容量
        reviewer_options = [
            AssignmentReviewerOption(
                id=str(reviewer.id),
                email=reviewer.email,
                capacity=reviewer.capacity,
                assigned_count=sum(
                    task.reviewer_id == reviewer.id and not task.historical
                    for task in plan.tasks
                ),
                keywords=list(reviewer.keywords),
            )
            for reviewer in plan.reviewers
        ]

        # 转换任务列表与缺额明细，所有主键统一序列化为字符串
        task_items = [
            PlanTaskResponse(
                id=str(task.id),
                paper_id=str(task.paper_id),
                reviewer_id=str(task.reviewer_id),
                paper_number=task.paper_number,
                paper_title=task.paper_title,
                reviewer_name=task.reviewer_name,
                reviewer_email=task.reviewer_email,
                anonymous_code=task.anonymous_code,
                assignment_source=task.assignment_source,
                published_at=task.published_at,
                historical=task.historical,
                assignment_note=task.assignment_note,
                shared_keywords=task.shared_keywords,
                eligible_pair=task.eligible_pair,
            )
            for task in plan.tasks
        ]

        shortage_items = [
            PlanShortageResponse(
                paper_id=str(item.paper_id),
                paper_number=papers[item.paper_id].paper_number,
                paper_title=papers[item.paper_id].title,
                missing=item.missing,
                candidate_count=item.candidate_count,
                reason=item.reason,
            )
            for item in plan.shortages
        ]

        warnings = [
            f'论文{papers[item.paper_id].paper_number}仍缺{item.missing}位审稿人'
            for item in plan.shortages
        ]

        return cls(
            conference_id=str(plan.conference_id),
            target_review_count=plan.target_review_count,
            eligible_paper_count=sum(paper.eligible for paper in plan.papers),
            can_generate=plan.can_generate,
            plan_exists=plan.plan_exists,
            papers=paper_options,
            reviewers=reviewer_options,
            warnings=warnings,
            tasks=task_items,
            shortages=shortage_items,
        )
