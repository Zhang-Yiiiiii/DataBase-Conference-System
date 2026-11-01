from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.reviewers.schemas import ReviewerCreate, ReviewerAdded, ReviewerList
from app.modules.reviewers.service import ReviewerService

router = APIRouter(prefix='/api/manage/conferences/{conference_id}/reviewers', tags=['会议审稿人'])


def get_reviewer_service(request: Request) -> ReviewerService:
    """取得应用组装好的审稿人服务。"""
    return request.app.state.reviewer_service


@router.post('', response_model=ReviewerAdded, dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def add_reviewer(data: ReviewerCreate, response: Response,
                 conference_id: int = Path(ge=1, le=9223372036854775807),
                 user: SessionUser = Depends(get_current_user), service: ReviewerService = Depends(get_reviewer_service)) -> ReviewerAdded:
    """使用当前会话的管理员身份添加审稿人，新增返回201，重复返回200。"""
    result = service.add(conference_id, user['id'], data)
    response.status_code = 201 if result.membership_created else 200
    response.headers['Cache-Control'] = 'no-store'
    return result


@router.get('', response_model=ReviewerList)
def list_reviewers(response: Response, conference_id: int = Path(ge=1, le=9223372036854775807),
                   page: int = Query(default=1, ge=1), page_size: int = Query(default=10, ge=1, le=100),
                   user: SessionUser = Depends(get_current_user), service: ReviewerService = Depends(get_reviewer_service)) -> ReviewerList:
    """读取本会议的审稿人分页，联系方式只向本会议管理员开放。"""
    response.headers['Cache-Control'] = 'no-store'
    return service.list_page(conference_id, user['id'], page, page_size)
