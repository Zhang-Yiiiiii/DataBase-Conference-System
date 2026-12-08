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

router = APIRouter(
    prefix='/api/manage/conferences/{conference_id}',
    tags=['补交与单篇期限'],
)


def get_deadline_service(request: Request) -> PaperDeadlineService:
    """取得应用组装的期限服务。"""
    return request.app.state.paper_deadline_service


def respond(
    response: Response,
    result: tuple[PaperDeadlineResponse, str],
) -> PaperDeadlineResponse:
    """返回当前配置并附上版本号，私有管理数据不缓存。"""
    response.headers['ETag'] = result[1]
    response.headers['Cache-Control'] = 'no-store'
    return result[0]


@router.get('/papers/{paper_id}/deadlines', response_model=PaperDeadlineResponse)
def read(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    paper_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: PaperDeadlineService = Depends(get_deadline_service),
) -> PaperDeadlineResponse:
    """本会议管理员读取单篇时间及各任务提交状态。"""
    return respond(response, service.read(conference_id, paper_id, user['id']))


@router.put(
    '/papers/{paper_id}/deadlines',
    response_model=PaperDeadlineResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def save(
    data: PaperDeadlineUpdate,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    paper_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: PaperDeadlineService = Depends(get_deadline_service),
) -> PaperDeadlineResponse:
    """保存四项例外值，If-Match来自最近读取的整篇期限版本。"""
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
    conference_id: int = Path(ge=1, le=9223372036854775807),
    task_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: PaperDeadlineService = Depends(get_deadline_service),
) -> PaperDeadlineResponse:
    """同时保存原任务补交截止及该论文后续期限，任何一步失败整体回滚。"""
    return respond(
        response,
        service.save(conference_id, user['id'], data, expected_etag, task_id=task_id),
    )
