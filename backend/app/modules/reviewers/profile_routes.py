"""定义专家会议资料的 HTTP 接口。"""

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
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api', tags=['审稿人会议资料'])


@router.get('/me/reviewer-conferences', response_model=ReviewerConferenceList)
def own_conferences(
    response: Response,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    user: SessionUser = Depends(get_current_user),
    service: ReviewerService = Depends(get_reviewer_service),
) -> ReviewerConferenceList:
    """分页读取当前账号拥有审稿身份的会议。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前页拥有审稿身份的会议和符合条件的会议总数。
    """
    response.headers['Cache-Control'] = 'no-store'
    return service.own_conferences(user['id'], page, page_size)


@router.get('/conferences/{conference_id}/me/reviewer', response_model=ReviewerProfile)
def get_profile(
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ReviewerService = Depends(get_reviewer_service),
) -> ReviewerProfile:
    """读取本人会议资料，并返回编辑时使用的内容版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        审稿人在本会议的领域关键词、设定容量和任务占用数量。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ReviewerService = Depends(get_reviewer_service),
) -> ReviewerProfile:
    """审稿人保存本人在指定会议的审稿领域和容量。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        保存后的审稿容量、领域关键词及当前任务占用数。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    reviewer_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ReviewerService = Depends(get_reviewer_service),
) -> ReviewerProfile:
    """本会议管理员查看指定审稿人的领域、总容量及已占用数。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        reviewer_id: 负责评审的用户账号编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        审稿人在本会议的领域关键词、设定容量和任务占用数量。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    reviewer_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ReviewerService = Depends(get_reviewer_service),
) -> ReviewerProfile:
    """管理员修改本会议审稿资料，容量不得低于当前任务占用。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        reviewer_id: 负责评审的用户账号编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        管理员保存后的审稿人容量、领域关键词及任务占用数。
    """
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
