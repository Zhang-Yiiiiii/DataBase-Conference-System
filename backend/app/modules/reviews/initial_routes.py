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

router = APIRouter(prefix='/api/review-tasks/{task_id}/initial-review', tags=['初审表'])


def get_initial_service(request: Request) -> InitialReviewService:
    """取得应用组装的初审服务。"""
    return request.app.state.initial_review_service


def respond(
    response: Response,
    result: tuple[InitialReviewResponse, str],
) -> InitialReviewResponse:
    """把最新版本放入响应头，私有评审内容不缓存。"""
    response.headers['ETag'] = result[1]
    response.headers['Cache-Control'] = 'no-store'
    return result[0]


@router.get('', response_model=InitialReviewResponse)
def read(
    response: Response,
    task_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: InitialReviewService = Depends(get_initial_service),
) -> InitialReviewResponse:
    """读取本人初审及版本，未保存时返回空表单。"""
    return respond(response, service.read(task_id, user['id']))


@router.put(
    '',
    response_model=InitialReviewResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def save(
    data: InitialReviewForm,
    response: Response,
    task_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: InitialReviewService = Depends(get_initial_service),
) -> InitialReviewResponse:
    """暂存整份表单；If-Match来自最近读取或保存的响应。"""
    return respond(response, service.save(task_id, user['id'], data, expected_etag))


@router.post(
    '/submit',
    response_model=InitialReviewResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def submit(
    data: InitialReviewForm,
    response: Response,
    task_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: InitialReviewService = Depends(get_initial_service),
) -> InitialReviewResponse:
    """校验完整表单后正式提交，截止前可继续保存完整修改。"""
    return respond(
        response,
        service.save(task_id, user['id'], data, expected_etag, submit=True),
    )
