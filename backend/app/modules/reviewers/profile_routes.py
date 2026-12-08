from fastapi import APIRouter, Depends, Header, Path, Query, Response

from app.modules.auth.dependencies import (
    get_current_user,
    require_csrf,
    require_json_origin,
)
from app.modules.auth.types import SessionUser
from app.modules.reviewers.routes import get_reviewer_service
from app.modules.reviewers.schemas import (
    ReviewerConferenceList,
    ReviewerProfile,
    ReviewerProfileUpdate,
)
from app.modules.reviewers.service import ReviewerService

router = APIRouter(prefix='/api', tags=['审稿人会议资料'])


@router.get('/me/reviewer-conferences', response_model=ReviewerConferenceList)
def own_conferences(
    response: Response,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    user: SessionUser = Depends(get_current_user),
    service: ReviewerService = Depends(get_reviewer_service),
) -> ReviewerConferenceList:
    """分页读取当前账号拥有审稿身份的会议。"""
    response.headers['Cache-Control'] = 'no-store'
    return service.own_conferences(user['id'], page, page_size)


@router.get('/conferences/{conference_id}/me/reviewer', response_model=ReviewerProfile)
def get_profile(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ReviewerService = Depends(get_reviewer_service),
) -> ReviewerProfile:
    """读取本人会议资料，并返回编辑时使用的内容版本。"""
    result = service.profile(conference_id, user['id'])
    response.headers['ETag'] = service.profile_etag(conference_id, user['id'], result)
    response.headers['Cache-Control'] = 'no-store'
    return result


@router.put(
    '/conferences/{conference_id}/me/reviewer',
    response_model=ReviewerProfile,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def update_profile(
    data: ReviewerProfileUpdate,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ReviewerService = Depends(get_reviewer_service),
) -> ReviewerProfile:
    """按会话身份和If-Match保存资料，服务层再次检查容量下限。"""
    result = service.update_profile(conference_id, user['id'], data, expected_etag)
    response.headers['ETag'] = service.profile_etag(conference_id, user['id'], result)
    response.headers['Cache-Control'] = 'no-store'
    return result


@router.get(
    '/manage/conferences/{conference_id}/reviewers/{reviewer_id}',
    response_model=ReviewerProfile,
)
def managed_profile(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    reviewer_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ReviewerService = Depends(get_reviewer_service),
) -> ReviewerProfile:
    """本会议管理员查看指定审稿人的领域、总容量及已占用数。"""
    response.headers['Cache-Control'] = 'no-store'
    result = service.profile(conference_id, reviewer_id, user['id'])
    response.headers['ETag'] = service.profile_etag(conference_id, reviewer_id, result)
    return result


@router.put(
    '/manage/conferences/{conference_id}/reviewers/{reviewer_id}',
    response_model=ReviewerProfile,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def managed_update(
    data: ReviewerProfileUpdate,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    reviewer_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ReviewerService = Depends(get_reviewer_service),
) -> ReviewerProfile:
    """管理员修改本会议审稿资料，容量不得低于当前任务占用。"""
    result = service.update_profile(
        conference_id,
        reviewer_id,
        data,
        expected_etag,
        user['id'],
    )
    response.headers['ETag'] = service.profile_etag(conference_id, reviewer_id, result)
    response.headers['Cache-Control'] = 'no-store'
    return result
