"""提供个人资料管理的 HTTP 接口。"""

from app.modules.auth.types import SessionUser
from app.modules.users.service import ProfileService
from app.modules.users.types import ProfileData
from fastapi import APIRouter, Depends, Header, Query, Request, Response

from app.modules.auth.dependencies import get_current_user, get_platform_admin
from app.modules.users.schemas import ProfileResponse, ProfileUpdate, UserListResponse
from app.modules.auth.dependencies import require_json_origin, require_csrf

router = APIRouter(prefix="/api", tags=["个人资料"])


def get_profile_service(request: Request) -> ProfileService:
    """从当前请求所属应用的 app.state 中取得个人资料服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.profile_service


@router.get("/me", response_model=ProfileResponse)
def get_my_profile(
    response: Response,
    user: SessionUser = Depends(get_current_user),
    service: ProfileService = Depends(get_profile_service),
) -> ProfileData:
    """当前登录用户查看本人资料及当前的编辑版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        供当前用户查看和编辑的个人资料。
    """
    profile = service.get_profile(user["id"])
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = '"' + profile["updated_at"].isoformat() + '"'
    return profile


@router.put(
    "/me",
    response_model=ProfileResponse,
    dependencies=[
        Depends(require_json_origin),
        Depends(require_csrf),
    ],
)
def update_my_profile(
    data: ProfileUpdate,
    response: Response,
    expected_etag: str = Header(..., alias="If-Match"),
    user: SessionUser = Depends(get_current_user),
    service: ProfileService = Depends(get_profile_service),
) -> ProfileData:
    """当前登录用户保存个人资料的修改及所选头像。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        供当前用户查看和编辑的个人资料。
    """
    profile = service.update_profile(user["id"], data, expected_etag)
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = '"' + profile["updated_at"].isoformat() + '"'

    return profile


@router.get("/platform/users", response_model=UserListResponse)
def search_users(
    response: Response,
    q: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: SessionUser = Depends(get_platform_admin),
    service: ProfileService = Depends(get_profile_service),
) -> UserListResponse:
    """平台管理员按姓名或邮箱查询可选的会议管理员。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        q: 按页面检索条件输入的查询词。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        平台管理员查询到的账号分页及匹配总数。
    """
    result = service.search_users(keyword=q, page=page, page_size=page_size)
    response.headers["Cache-Control"] = "no-store"
    return result