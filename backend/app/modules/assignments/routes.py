"""提供论文与审稿人分配的 HTTP 接口。"""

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
from app.core.constants import MAX_BIGINT

router = APIRouter(
    prefix='/api/manage/conferences/{conference_id}/assignment-plan',
    tags=['评审分配方案'],
)


def get_assignment_service(request: Request) -> AssignmentService:
    """获取供会议管理员操作审稿方案的分配服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.assignment_service


@router.get('', response_model=AssignmentPlanResponse)
def get_plan(
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: AssignmentService = Depends(get_assignment_service),
) -> AssignmentPlanResponse:
    """会议管理员查看已有审稿方案、任务数量和缺额。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        管理员可查看的评审分配任务、缺额、候选资料及可执行操作。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: AssignmentService = Depends(get_assignment_service),
) -> AssignmentPlanResponse:
    """会议管理员生成或重新生成待确认的评审分配方案。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        供界面展示的业务详情和当前可执行的操作。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: AssignmentService = Depends(get_assignment_service),
) -> AssignmentPlanResponse:
    """会议管理员手动添加一项待发布的审稿任务。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        供界面展示的业务详情和当前可执行的操作。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    task_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: AssignmentService = Depends(get_assignment_service),
) -> AssignmentPlanResponse:
    """会议管理员移除一项尚未发布的指定审稿任务。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        task_id: 目标审稿任务的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        供界面展示的业务详情和当前可执行的操作。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: AssignmentService = Depends(get_assignment_service),
) -> AssignmentPlanResponse:
    """会议管理员发布有效的待确认任务并查看缺额。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        供界面展示的业务详情和当前可执行的操作。
    """
    plan = service.publish(conference_id, user['id'], expected_etag)

    response.headers['ETag'] = plan.etag
    response.headers['Cache-Control'] = 'no-store'
    return AssignmentPlanResponse.from_plan(plan)
