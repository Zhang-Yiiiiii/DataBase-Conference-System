from fastapi import APIRouter, Depends, Header, Path, Request, Response

from app.modules.assignments.schemas import (
    AssignmentPlanResponse,
    GeneratePlanRequest,
    ManualAssignmentRequest,
)
from app.modules.assignments.service import AssignmentService
from app.modules.auth.dependencies import (
    get_current_user,
    require_csrf,
    require_json_origin,
)
from app.modules.auth.types import SessionUser

router = APIRouter(
    prefix='/api/manage/conferences/{conference_id}/assignment-plan',
    tags=['评审分配方案'],
)


def get_assignment_service(request: Request) -> AssignmentService:
    """取得应用组装好的分配服务。"""
    return request.app.state.assignment_service


@router.get('', response_model=AssignmentPlanResponse)
def get_plan(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: AssignmentService = Depends(get_assignment_service),
) -> AssignmentPlanResponse:
    """本会议管理员读取已保存方案，ETag用于生成时检查版本。"""
    plan = service.get_plan(conference_id, user['id'])

    # 写入方案版本号并禁用浏览器缓存，防止并发编辑读取陈旧状态
    response.headers['ETag'] = plan.etag
    response.headers['Cache-Control'] = 'no-store'
    return AssignmentPlanResponse.from_plan(plan)


@router.post(
    '/generate',
    response_model=AssignmentPlanResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def generate_plan(
    data: GeneratePlanRequest,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: AssignmentService = Depends(get_assignment_service),
) -> AssignmentPlanResponse:
    """按当前数据库资料生成待确认方案；不发布任务，不接受前端指定分配结果。"""
    plan = service.generate(conference_id, user['id'], expected_etag)

    # 返回最新方案版本，供后续调整或发布做乐观锁校验
    response.headers['ETag'] = plan.etag
    response.headers['Cache-Control'] = 'no-store'
    return AssignmentPlanResponse.from_plan(plan)


@router.post(
    '/tasks',
    response_model=AssignmentPlanResponse,
    status_code=201,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def add_task(
    data: ManualAssignmentRequest,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: AssignmentService = Depends(get_assignment_service),
) -> AssignmentPlanResponse:
    """人工新增待发布任务，返回完整最新方案及版本。"""
    plan = service.add_task(
        conference_id,
        user['id'],
        data.paper_id,
        data.reviewer_id,
        data.assignment_note,
        expected_etag,
    )

    response.headers['ETag'] = plan.etag
    response.headers['Cache-Control'] = 'no-store'
    return AssignmentPlanResponse.from_plan(plan)


@router.delete(
    '/tasks/{task_id}',
    response_model=AssignmentPlanResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def remove_task(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    task_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: AssignmentService = Depends(get_assignment_service),
) -> AssignmentPlanResponse:
    """移除尚未发布的任务，返回更新后的容量与缺额。"""
    plan = service.remove_task(conference_id, user['id'], task_id, expected_etag)

    response.headers['ETag'] = plan.etag
    response.headers['Cache-Control'] = 'no-store'
    return AssignmentPlanResponse.from_plan(plan)


@router.post(
    '/publish',
    response_model=AssignmentPlanResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def publish(
    data: GeneratePlanRequest,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: AssignmentService = Depends(get_assignment_service),
) -> AssignmentPlanResponse:
    """确认发布有效草案，缺额通过warnings提醒；再次调用不改写发布时间。"""
    plan = service.publish(conference_id, user['id'], expected_etag)

    response.headers['ETag'] = plan.etag
    response.headers['Cache-Control'] = 'no-store'
    return AssignmentPlanResponse.from_plan(plan)
