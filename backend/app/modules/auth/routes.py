"""提供账号认证的 HTTP 接口。"""

from app.modules.auth.service import AuthService
from app.modules.auth.types import SessionData
from fastapi import APIRouter, Depends, Request, Response

from app.modules.auth.dependencies import COOKIE_NAME, get_auth_service, require_csrf, require_json_origin
from app.modules.auth.schemas import InitialPasswordRequest, LoginRequest, SessionResponse
from app.modules.auth.schemas import RegisterRequest, RegisterResponse
from app.modules.auth.limits import RegistrationLimiter

router = APIRouter(prefix="/api/auth", tags=["账号"])


@router.post("/register", status_code=202, response_model=RegisterResponse,
             dependencies=[Depends(require_json_origin)])
def register(data: RegisterRequest, request: Request, response: Response,
             service: AuthService = Depends(get_auth_service)) -> RegisterResponse:
    """接收新用户的邮箱注册申请并返回统一受理结果。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        request: 当前 HTTP 请求。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        service: 路由使用的业务服务。

    Returns:
        供注册或密码重发页面展示的统一受理提示。
    """
    ip = request.client.host if request.client else "unknown"
    limiter: RegistrationLimiter = request.app.state.registration_limiter
    limiter.check(ip)
    service.register(str(data.email))
    response.headers["Cache-Control"] = "no-store"
    return RegisterResponse()


@router.post("/initial-password/resend", status_code=202, response_model=RegisterResponse,
             dependencies=[Depends(require_json_origin)])
def resend_initial_password(data: RegisterRequest, request: Request, response: Response,
                            service: AuthService = Depends(get_auth_service)) -> RegisterResponse:
    """受理尚未完成首次改密用户的初始密码重发申请。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        request: 当前 HTTP 请求。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        service: 路由使用的业务服务。

    Returns:
        供注册或密码重发页面展示的统一受理提示。
    """
    ip = request.client.host if request.client else "unknown"
    limiter: RegistrationLimiter = request.app.state.registration_limiter
    limiter.check(ip)
    service.resend_initial_password(str(data.email))
    response.headers["Cache-Control"] = "no-store"
    return RegisterResponse()


@router.post("/login", response_model=SessionResponse, dependencies=[Depends(require_json_origin)])
def login(data: LoginRequest, request: Request, response: Response, service: AuthService = Depends(get_auth_service)) -> SessionData:
    """用户使用邮箱和密码登录并建立浏览器会话。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        request: 当前 HTTP 请求。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        service: 路由使用的业务服务。

    Returns:
        三元组，依次是会话凭证、有效秒数和用户登录状态。
    """
    ip = request.client.host if request.client else "unknown"
    limiter = request.app.state.login_limiter
    limiter.check(ip, str(data.email))
    token, lifetime, result = service.login(str(data.email), data.password)
    limiter.clear_account(ip, str(data.email))
    # 浏览器保存会话 Cookie，后续请求自动携带；前端脚本不能读取它
    response.set_cookie(COOKIE_NAME, token, max_age=lifetime, httponly=True,
                        secure=request.app.state.settings.cookie_secure, samesite="lax", path="/")
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/session", response_model=SessionResponse)
def get_session(request: Request, response: Response, service: AuthService = Depends(get_auth_service)) -> SessionData:
    """恢复当前浏览器会话对应的用户登录状态。

    Args:
        request: 当前 HTTP 请求。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        service: 路由使用的业务服务。

    Returns:
        有效 Cookie 所属账号的登录状态和下一步操作。
    """
    token = request.cookies.get(COOKIE_NAME, "")
    user = service.resolve(token)
    response.headers["Cache-Control"] = "no-store"
    return service.describe_session(user, token)


@router.post("/password/initial", status_code=204,
             dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def change_initial_password(data: InitialPasswordRequest, request: Request, service: AuthService = Depends(get_auth_service)) -> Response:
    """用户首次登录后设置个人密码并结束当前会话。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        request: 当前 HTTP 请求。
        service: 路由使用的业务服务。

    Returns:
        无正文的改密响应，清除浏览器的旧会话 Cookie。
    """
    ip = request.client.host if request.client else "unknown"
    request.app.state.login_limiter.check(ip, "initial-password")
    service.change_initial_password(request.cookies.get(COOKIE_NAME, ""), data)
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@router.post("/logout", status_code=204, dependencies=[Depends(require_json_origin)])
def logout(request: Request, service: AuthService = Depends(get_auth_service)) -> Response:
    """用户退出登录并使当前浏览器会话立即失效。

    Args:
        request: 当前 HTTP 请求。
        service: 路由使用的业务服务。

    Returns:
        无正文的退出响应，清除浏览器会话 Cookie。
    """
    token = request.cookies.get(COOKIE_NAME)
    if token:
        require_csrf(request, service)
        service.logout(token)
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(COOKIE_NAME, path="/")
    return response
