"""提供账号认证的会话识别和授权检查。"""

from app.modules.auth.service import AuthService
from app.modules.auth.types import SessionUser
import hmac

from fastapi import Depends, Request

from app.core.errors import BusinessError

COOKIE_NAME = "conference_session"


def get_auth_service(request: Request) -> AuthService:
    """从当前请求所属应用的 app.state 中取得认证服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.auth_service


def require_json_origin(request: Request) -> None:
    """校验业务请求的访问来源和 JSON 内容类型。

    Args:
        request: 当前 HTTP 请求。

    Raises:
        BusinessError: 请求来源不允许、请求需要使用 JSON 格式。
    """
    if request.headers.get("origin") not in request.app.state.settings.allowed_origins:
        raise BusinessError("INVALID_ORIGIN", "请求来源不允许", 403)
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise BusinessError("JSON_REQUIRED", "请求需要使用 JSON 格式", 415)


def require_csrf(request: Request, service: AuthService = Depends(get_auth_service)) -> None:
    """检查请求头中的 CSRF 值是否与当前会话对应。

    Args:
        request: 当前 HTTP 请求。
        service: 路由使用的业务服务。

    Raises:
        BusinessError: 请求校验失败，请刷新页面后重试。
    """
    token = request.cookies.get(COOKIE_NAME, "")
    provided = request.headers.get("x-csrf-token", "")
    if not token or not hmac.compare_digest(service.csrf_token(token).encode(), provided.encode()):
        raise BusinessError("INVALID_CSRF", "请求校验失败，请刷新页面后重试", 403)


def get_current_user(request: Request, service: AuthService = Depends(get_auth_service)) -> SessionUser:
    """取得已登录且完成首次改密的用户，供业务路由使用。

    Args:
        request: 当前 HTTP 请求。
        service: 路由使用的业务服务。

    Returns:
        当前会话中的用户账号、首次改密状态和平台权限。

    Raises:
        BusinessError: 请先修改初始密码。
    """
    user = service.resolve(request.cookies.get(COOKIE_NAME))
    if user["must_change_password"]:
        raise BusinessError("INITIAL_PASSWORD_REQUIRED", "请先修改初始密码", 403)
    return user


def get_platform_admin(user: SessionUser = Depends(get_current_user)) -> SessionUser:
    """取得有平台管理权限的当前用户，供平台管理路由使用。

    Args:
        user: 当前认证用户或用于本次操作的用户资料。

    Returns:
        已确认具有平台管理权限的会话用户。

    Raises:
        BusinessError: 需要平台管理员权限。
    """
    if not user["is_platform_admin"]:
        raise BusinessError("PLATFORM_ADMIN_REQUIRED", "需要平台管理员权限", 403)
    return user
