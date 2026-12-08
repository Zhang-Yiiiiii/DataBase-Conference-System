from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.modules.assignments.types import AssignmentPlan


class GeneratePlanRequest(BaseModel):
    """生成使用当前会议配置，不从前端接收任务、权限或容量数据。"""

    model_config = ConfigDict(extra='forbid')


class ManualAssignmentRequest(BaseModel):
    """人工选择必须填写原因，账号身份由服务端检查。"""

    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    paper_id: int = Field(ge=1, le=9223372036854775807)
    reviewer_id: int = Field(ge=1, le=9223372036854775807)
    assignment_note: str = Field(min_length=1, max_length=500)


class AssignmentPaperOption(BaseModel):
    id: str
    paper_number: str
    title: str


class AssignmentReviewerOption(BaseModel):
    id: str
    email: str
    capacity: int
    assigned_count: int
    keywords: list[str]


class PlanTaskResponse(BaseModel):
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
    paper_id: str
    paper_number: str
    paper_title: str
    missing: int
    candidate_count: int
    reason: str


class AssignmentPlanResponse(BaseModel):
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
        """内部整数编号转为字符串，管理端显示名称，不返回算法内部快照。"""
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
