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

router = APIRouter(prefix='/api', tags=['初审意见与讨论'])


def get_discussion_service(request: Request) -> DiscussionService:
    """取得当前应用的讨论服务。"""
    return request.app.state.discussion_service


@router.get('/papers/{paper_id}/reviews', response_model=PaperReviews)
def author_reviews(
    response: Response,
    paper_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: DiscussionService = Depends(get_discussion_service),
) -> PaperReviews:
    """论文提交人读取已发布的匿名初审。"""
    response.headers['Cache-Control'] = 'no-store'
    return service.paper_reviews(paper_id, user['id'])


@router.get(
    '/manage/conferences/{conference_id}/papers/{paper_id}/reviews',
    response_model=PaperReviews,
)
def managed_reviews(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    paper_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: DiscussionService = Depends(get_discussion_service),
) -> PaperReviews:
    """本会议管理员读取已提交初审和缺失数量，草稿不返回。"""
    response.headers['Cache-Control'] = 'no-store'
    return service.paper_reviews(paper_id, user['id'], conference_id)


@router.get('/review-tasks/{task_id}/replies', response_model=DiscussionResponse)
def replies(
    response: Response,
    task_id: int = Path(ge=1, le=9223372036854775807),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: SessionUser = Depends(get_current_user),
    service: DiscussionService = Depends(get_discussion_service),
) -> DiscussionResponse:
    """参与者读取讨论，会议管理员只读，回复身份由服务匿名化。"""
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
    task_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: DiscussionService = Depends(get_discussion_service),
) -> DiscussionResponse:
    """在有效窗口发表回复，返回包含新回复的最后一页。"""
    response.headers['Cache-Control'] = 'no-store'
    return service.discussion(task_id, user['id'], reply=data)
