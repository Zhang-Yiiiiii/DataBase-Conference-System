"""定义论文例外期限与审稿补交的 HTTP 接口。"""

from fastapi import APIRouter, Depends, Header, Path, Request, Response

from app.modules.auth.dependencies import (
    get_current_user,
    require_csrf,
    require_json_origin,
)
from app.modules.auth.types import SessionUser
from app.modules.reviews.deadline_schemas import (
    PaperDeadlineResponse,
    PaperDeadlineUpdate,
    ReviewExtensionUpdate,
)
from app.modules.reviews.deadline_service import PaperDeadlineService
from app.core.constants import MAX_BIGINT

router = APIRouter(
    prefix='/api/manage/conferences/{conference_id}',
    tags=['补交与单篇期限'],
)


def get_deadline_service(request: Request) -> PaperDeadlineService:
    """获取供会议管理员配置补交和例外期限的服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.paper_deadline_service


def respond(
    response: Response,
    result: tuple[PaperDeadlineResponse, str],
) -> PaperDeadlineResponse:
    """返回当前配置并附上版本号，私有管理数据不缓存。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        result: 本次提交、校验或检查所得的业务结果。

    Returns:
        论文阶段期限、各任务补交期限及管理员可编辑的范围。
    """
    response.headers['ETag'] = result[1]
    response.headers['Cache-Control'] = 'no-store'
    return result[0]


@router.get('/papers/{paper_id}/deadlines', response_model=PaperDeadlineResponse)
def read(
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: PaperDeadlineService = Depends(get_deadline_service),
) -> PaperDeadlineResponse:
    """本会议管理员读取单篇时间及各任务提交状态。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        paper_id: 目标论文的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        论文阶段期限、各任务补交期限及管理员可编辑的范围。
    """
    return respond(response, service.read(conference_id, paper_id, user['id']))


@router.put(
    '/papers/{paper_id}/deadlines',
    response_model=PaperDeadlineResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def save(
    data: PaperDeadlineUpdate,
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: PaperDeadlineService = Depends(get_deadline_service),
) -> PaperDeadlineResponse:
    """会议管理员保存单篇论文的后续流程例外期限。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        paper_id: 目标论文的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        论文阶段期限、各任务补交期限及管理员可编辑的范围。
    """
    return respond(
        response,
        service.save(conference_id, user['id'], data, expected_etag, paper_id=paper_id),
    )


@router.put(
    '/review-tasks/{task_id}/extension',
    response_model=PaperDeadlineResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def extend(
    data: ReviewExtensionUpdate,
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    task_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: PaperDeadlineService = Depends(get_deadline_service),
) -> PaperDeadlineResponse:
    """会议管理员设置审稿补交截止及关联论文的后续期限。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        task_id: 目标审稿任务的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        论文阶段期限、各任务补交期限及管理员可编辑的范围。
    """
    return respond(
        response,
        service.save(conference_id, user['id'], data, expected_etag, task_id=task_id),
    )
