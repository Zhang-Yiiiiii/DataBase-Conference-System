from app.modules.auth.types import SessionUser
from app.modules.users.service import ProfileService
from app.modules.users.types import ProfileData
from fastapi import APIRouter, Depends, Header, Query, Request, Response

from app.modules.auth.dependencies import get_current_user, get_platform_admin
from app.modules.users.schemas import ProfileResponse, ProfileUpdate, UserListResponse
from app.modules.auth.dependencies import require_json_origin, require_csrf

router = APIRouter(prefix="/api", tags=["个人资料"])


def get_profile_service(request: Request) -> ProfileService:
    """从当前请求所属应用的 app.state 中取得个人资料服务。"""
    return request.app.state.profile_service


@router.get("/me", response_model=ProfileResponse)
def get_my_profile(
    response: Response,
    user: SessionUser = Depends(get_current_user),
    service: ProfileService = Depends(get_profile_service),
) -> ProfileData:
    """返回当前用户资料，并在 ETag 响应头中提供资料版本。

    response：用于设置响应头；user：依赖函数查询的当前登录用户。
    service：Depends 注入的个人资料服务。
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
    """接收个人资料修改请求，返回保存后的资料及新版本。

    data：请求体解析后的资料模型；response：用于设置响应头。
    expected_etag：FastAPI 从 If-Match 请求头读取的旧版本。
    user：当前登录用户；service：Depends 注入的个人资料服务。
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
    """查询用户列表，供平台管理员选择会议管理员。

    response：用于设置响应头；q：网址查询参数中的姓名或邮箱关键词。
    page：从1开始的页码；page_size：每页人数。
    user：经过平台管理员权限检查的当前用户。
    service：Depends 注入的个人资料服务，返回当前页用户和匹配总人数。
    """
    result = service.search_users(keyword=q, page=page, page_size=page_size)
    response.headers["Cache-Control"] = "no-store"
    return result