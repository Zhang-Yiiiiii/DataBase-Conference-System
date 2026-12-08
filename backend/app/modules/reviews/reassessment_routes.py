from fastapi import APIRouter, Depends, Header, Path, Request, Response

from app.modules.auth.dependencies import (
    get_current_user,
    require_csrf,
    require_json_origin,
)
from app.modules.auth.types import SessionUser
from app.modules.reviews.reassessment import (
    ReassessmentForm,
    ReassessmentResponse,
    ReassessmentService,
)

router = APIRouter(prefix='/api/review-tasks/{task_id}/reassessment', tags=['复评'])


def get_service(request: Request) -> ReassessmentService:
    """取得复评服务。"""
    return request.app.state.reassessment_service


def respond(
    response: Response,
    result: tuple[ReassessmentResponse, str],
) -> ReassessmentResponse:
    """返回复评和最新版本。"""
    response.headers['ETag'] = result[1]
    response.headers['Cache-Control'] = 'no-store'
    return result[0]


@router.get('', response_model=ReassessmentResponse)
def read(
    response: Response,
    task_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ReassessmentService = Depends(get_service),
) -> ReassessmentResponse:
    """对应审稿人读取本人复评及有效窗口。"""
    return respond(response, service.process(task_id, user['id']))


@router.put(
    '',
    response_model=ReassessmentResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def save(
    data: ReassessmentForm,
    response: Response,
    task_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ReassessmentService = Depends(get_service),
) -> ReassessmentResponse:
    """完整保存最终建议及理由，修改不覆盖初审。"""
    return respond(
        response,
        service.process(task_id, user['id'], data, expected_etag),
    )
