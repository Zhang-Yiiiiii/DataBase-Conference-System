"""提供会议专家管理的 HTTP 接口。"""

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.reviewers.schemas import ReviewerCreate, ReviewerAdded, ReviewerList
from app.modules.reviewers.service import ReviewerService
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api/manage/conferences/{conference_id}/reviewers', tags=['会议审稿人'])


def get_reviewer_service(request: Request) -> ReviewerService:
    """获取供会议审稿人查询和管理使用的应用服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.reviewer_service


@router.post('', response_model=ReviewerAdded, dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def add_reviewer(data: ReviewerCreate, response: Response,
                 conference_id: int = Path(ge=1, le=MAX_BIGINT),
                 user: SessionUser = Depends(get_current_user), service: ReviewerService = Depends(get_reviewer_service)) -> ReviewerAdded:
    """会议管理员按邮箱添加本会议的审稿人身份。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        新增的审稿人资料及账号、会议身份是否新建的标记。
    """
    result = service.add(conference_id, user['id'], data)
    response.status_code = 201 if result.membership_created else 200
    response.headers['Cache-Control'] = 'no-store'
    return result


@router.get('', response_model=ReviewerList)
def list_reviewers(response: Response, conference_id: int = Path(ge=1, le=MAX_BIGINT),
                   page: int = Query(default=1, ge=1), page_size: int = Query(default=10, ge=1, le=100),
                   user: SessionUser = Depends(get_current_user), service: ReviewerService = Depends(get_reviewer_service)) -> ReviewerList:
    """读取本会议的审稿人分页，联系方式只向本会议管理员开放。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前页审稿人资料及符合条件的记录总数。
    """
    response.headers['Cache-Control'] = 'no-store'
    return service.list_page(conference_id, user['id'], page, page_size)
