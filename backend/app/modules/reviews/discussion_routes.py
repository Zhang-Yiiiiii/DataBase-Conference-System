"""定义作者回复与审稿讨论的 HTTP 接口。"""

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.modules.auth.dependencies import (
    get_current_user,
    require_csrf,
    require_json_origin,
)
from app.modules.auth.types import SessionUser
from app.modules.reviews.discussion_schemas import (
    DiscussionResponse,
    PaperReviews,
    ReplyCreate,
)
from app.modules.reviews.discussion_service import DiscussionService
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api', tags=['初审意见与讨论'])


def get_discussion_service(request: Request) -> DiscussionService:
    """获取供作者与对应审稿人使用的评审讨论服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.discussion_service


@router.get('/papers/{paper_id}/reviews', response_model=PaperReviews)
def author_reviews(
    response: Response,
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: DiscussionService = Depends(get_discussion_service),
) -> PaperReviews:
    """论文提交人读取已发布的匿名初审。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        paper_id: 目标论文的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前可以查看的初审意见、收取进度及回复时段。
    """
    response.headers['Cache-Control'] = 'no-store'
    return service.paper_reviews(paper_id, user['id'])


@router.get(
    '/manage/conferences/{conference_id}/papers/{paper_id}/reviews',
    response_model=PaperReviews,
)
def managed_reviews(
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: DiscussionService = Depends(get_discussion_service),
) -> PaperReviews:
    """本会议管理员读取已提交初审和缺失数量，草稿不返回。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        paper_id: 目标论文的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前可以查看的初审意见、收取进度及回复时段。
    """
    response.headers['Cache-Control'] = 'no-store'
    return service.paper_reviews(paper_id, user['id'], conference_id)


@router.get('/review-tasks/{task_id}/replies', response_model=DiscussionResponse)
def replies(
    response: Response,
    task_id: int = Path(ge=1, le=MAX_BIGINT),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: SessionUser = Depends(get_current_user),
    service: DiscussionService = Depends(get_discussion_service),
) -> DiscussionResponse:
    """参与者读取讨论，会议管理员只读，回复身份由服务匿名化。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        task_id: 目标审稿任务的编号。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前评审意见及分页回复，附带访问者身份和发言权限。
    """
    response.headers['Cache-Control'] = 'no-store'
    return service.discussion(task_id, user['id'], page, page_size)


@router.post(
    '/review-tasks/{task_id}/replies',
    response_model=DiscussionResponse,
    status_code=201,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def add_reply(
    data: ReplyCreate,
    response: Response,
    task_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: DiscussionService = Depends(get_discussion_service),
) -> DiscussionResponse:
    """作者或对应审稿人在讨论开放期间发表新回复。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        task_id: 目标审稿任务的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前评审意见及分页回复，附带访问者身份和发言权限。
    """
    response.headers['Cache-Control'] = 'no-store'
    return service.discussion(task_id, user['id'], reply=data)
