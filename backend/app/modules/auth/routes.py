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
    """接收邮箱注册请求，返回统一的受理提示。

    data：请求体解析得到的邮箱。
    request：FastAPI 传入的请求，用于读取来源地址或 Cookie。
    response：FastAPI 提供的响应对象，用于设置响应头或 Cookie。
    service：Depends 注入的认证服务。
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
    """接收重发初始密码请求，返回统一的受理提示。

    data：请求体解析得到的邮箱。
    request：FastAPI 传入的请求，用于读取来源地址或 Cookie。
    response：FastAPI 提供的响应对象，用于设置响应头或 Cookie。
    service：Depends 注入的认证服务。
    """
    ip = request.client.host if request.client else "unknown"
    limiter: RegistrationLimiter = request.app.state.registration_limiter
    limiter.check(ip)
    service.resend_initial_password(str(data.email))
    response.headers["Cache-Control"] = "no-store"
    return RegisterResponse()


@router.post("/login", response_model=SessionResponse, dependencies=[Depends(require_json_origin)])
def login(data: LoginRequest, request: Request, response: Response, service: AuthService = Depends(get_auth_service)) -> SessionData:
    """处理登录请求，把会话凭证写入浏览器 Cookie。

    data：请求体中的邮箱和密码。
    request：FastAPI 传入的请求，用于读取来源地址或 Cookie。
    response：FastAPI 提供的响应对象，用于设置响应头或 Cookie。
    service：Depends 注入的认证服务。
    返回前端需要的登录状态。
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
    """根据 Cookie 恢复页面的登录状态。

    request：FastAPI 传入的请求，用于读取来源地址或 Cookie。
    response：FastAPI 提供的响应对象，用于设置响应头或 Cookie。
    service：Depends 注入的认证服务。
    返回用户信息和当前会话的 CSRF 校验值。
    """
    token = request.cookies.get(COOKIE_NAME, "")
    user = service.resolve(token)
    response.headers["Cache-Control"] = "no-store"
    return service.describe_session(user, token)


@router.post("/password/initial", status_code=204,
             dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def change_initial_password(data: InitialPasswordRequest, request: Request, service: AuthService = Depends(get_auth_service)) -> Response:
    """处理首次改密，成功后清除 Cookie 并返回无正文响应。

    data：当前密码和新密码；request：用于读取来源地址和 Cookie。
    service：Depends 注入的认证服务。
    """
    ip = request.client.host if request.client else "unknown"
    request.app.state.login_limiter.check(ip, "initial-password")
    service.change_initial_password(request.cookies.get(COOKIE_NAME, ""), data)
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@router.post("/logout", status_code=204, dependencies=[Depends(require_json_origin)])
def logout(request: Request, service: AuthService = Depends(get_auth_service)) -> Response:
    """撤销当前会话并清除浏览器 Cookie。

    request：用于读取 Cookie 和校验请求头；service：注入的认证服务。
    返回 HTTP 204 响应。
    """
    token = request.cookies.get(COOKIE_NAME)
    if token:
        require_csrf(request, service)
        service.logout(token)
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(COOKIE_NAME, path="/")
    return response
