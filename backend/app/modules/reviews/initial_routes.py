"""定义论文初审的 HTTP 接口。"""

from fastapi import APIRouter, Depends, Header, Path, Request, Response

from app.modules.auth.dependencies import (
    get_current_user,
    require_csrf,
    require_json_origin,
)
from app.modules.auth.types import SessionUser
from app.modules.reviews.initial_schemas import (
    InitialReviewForm,
    InitialReviewResponse,
)
from app.modules.reviews.initial_service import InitialReviewService
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api/review-tasks/{task_id}/initial-review', tags=['初审表'])


def get_initial_service(request: Request) -> InitialReviewService:
    """获取供审稿人读取、暂存和提交初审的服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.initial_review_service


def respond(
    response: Response,
    result: tuple[InitialReviewResponse, str],
) -> InitialReviewResponse:
    """把最新版本放入响应头，私有评审内容不缓存。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        result: 本次提交、校验或检查所得的业务结果。

    Returns:
        初审表的当前内容、提交状态及可编辑期限。
    """
    response.headers['ETag'] = result[1]
    response.headers['Cache-Control'] = 'no-store'
    return result[0]


@router.get('', response_model=InitialReviewResponse)
def read(
    response: Response,
    task_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: InitialReviewService = Depends(get_initial_service),
) -> InitialReviewResponse:
    """读取本人初审及版本，未保存时返回空表单。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        task_id: 目标审稿任务的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        初审表的当前内容、提交状态及可编辑期限。
    """
    return respond(response, service.read(task_id, user['id']))


@router.put(
    '',
    response_model=InitialReviewResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def save(
    data: InitialReviewForm,
    response: Response,
    task_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: InitialReviewService = Depends(get_initial_service),
) -> InitialReviewResponse:
    """审稿人暂存尚未填完的初审表或修改已有记录。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        task_id: 目标审稿任务的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        初审表的当前内容、提交状态及可编辑期限。
    """
    return respond(response, service.save(task_id, user['id'], data, expected_etag))


@router.post(
    '/submit',
    response_model=InitialReviewResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def submit(
    data: InitialReviewForm,
    response: Response,
    task_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: InitialReviewService = Depends(get_initial_service),
) -> InitialReviewResponse:
    """校验完整表单后正式提交，截止前可继续保存完整修改。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        task_id: 目标审稿任务的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        初审表的当前内容、提交状态及可编辑期限。
    """
    return respond(
        response,
        service.save(task_id, user['id'], data, expected_etag, submit=True),
    )
