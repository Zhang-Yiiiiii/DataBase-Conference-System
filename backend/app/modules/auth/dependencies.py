from app.modules.auth.service import AuthService
from app.modules.auth.types import SessionUser
import hmac

from fastapi import Depends, Request

from app.core.errors import BusinessError

COOKIE_NAME = "conference_session"


def get_auth_service(request: Request) -> AuthService:
    """从当前请求所属应用的 app.state 中取得认证服务。"""
    return request.app.state.auth_service


def require_json_origin(request: Request) -> None:
    """检查 request 中的来源和内容类型，不符合要求时抛出业务异常。"""
    if request.headers.get("origin") not in request.app.state.settings.allowed_origins:
        raise BusinessError("INVALID_ORIGIN", "请求来源不允许", 403)
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise BusinessError("JSON_REQUIRED", "请求需要使用 JSON 格式", 415)


def require_csrf(request: Request, service: AuthService = Depends(get_auth_service)) -> None:
    """检查请求头中的 CSRF 值是否与当前会话对应。

    request：FastAPI 传入的请求，用于读取 Cookie 和请求头。
    service：通过 Depends 取得的认证服务，用于计算预期的校验值。
    """
    token = request.cookies.get(COOKIE_NAME, "")
    provided = request.headers.get("x-csrf-token", "")
    if not token or not hmac.compare_digest(service.csrf_token(token).encode(), provided.encode()):
        raise BusinessError("INVALID_CSRF", "请求校验失败，请刷新页面后重试", 403)


def get_current_user(request: Request, service: AuthService = Depends(get_auth_service)) -> SessionUser:
    """取得已登录且完成首次改密的用户，供业务路由使用。

    request：当前请求，从 Cookie 读取会话凭证。
    service：Depends 注入的认证服务。
    返回当前用户；登录失效或尚未改密时抛出业务异常。
    """
    user = service.resolve(request.cookies.get(COOKIE_NAME))
    if user["must_change_password"]:
        raise BusinessError("INITIAL_PASSWORD_REQUIRED", "请先修改初始密码", 403)
    return user


def get_platform_admin(user: SessionUser = Depends(get_current_user)) -> SessionUser:
    """取得有平台管理权限的当前用户，供平台管理路由使用。

    user：get_current_user 从数据库查询的登录用户，已检查首次改密状态。
    返回通过权限检查的用户，普通用户访问时抛出 403 错误。
    """
    if not user["is_platform_admin"]:
        raise BusinessError("PLATFORM_ADMIN_REQUIRED", "需要平台管理员权限", 403)
    return user
