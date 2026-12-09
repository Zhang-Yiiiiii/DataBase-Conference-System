"""定义密码找回的 HTTP 接口。"""

from fastapi import APIRouter, Depends, Request, Response
from app.modules.auth.dependencies import COOKIE_NAME, require_csrf, require_json_origin
from app.modules.auth.schemas import RegisterRequest, RegisterResponse, InitialPasswordRequest
from app.modules.auth.recovery import RecoveryService, ResetConfirm

router = APIRouter(prefix='/api/auth', tags=['密码管理'])


def get_recovery(request: Request, response: Response) -> RecoveryService:
    """读取密码服务，密码相关响应不缓存。

    Args:
        request: 当前 HTTP 请求。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    response.headers['Cache-Control'] = 'no-store'
    return request.app.state.recovery_service


@router.post('/password-reset/request', status_code=202, dependencies=[Depends(require_json_origin)])
def request_reset(data: RegisterRequest, request: Request, service: RecoveryService = Depends(get_recovery)) -> RegisterResponse:
    """用户通过注册邮箱申请发送一次性密码重置链接。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        request: 当前 HTTP 请求。
        service: 路由使用的业务服务。

    Returns:
        供注册或密码重发页面展示的统一受理提示。
    """
    request.app.state.registration_limiter.check(request.client.host if request.client else 'unknown')
    service.request(str(data.email))
    return RegisterResponse(message='申请已受理，如邮箱已注册且符合发送条件，请查收重置邮件')


@router.post('/password-reset/confirm', status_code=204, dependencies=[Depends(require_json_origin)])
def confirm_reset(data: ResetConfirm, request: Request, service: RecoveryService = Depends(get_recovery)) -> Response:
    """用户凭邮件里的重置链接为自己的账号设置新密码。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        request: 当前 HTTP 请求。
        service: 路由使用的业务服务。

    Returns:
        业务操作对应的 HTTP 响应，包含接口所需的状态码和响应头。
    """
    request.app.state.login_limiter.check(request.client.host if request.client else 'unknown', 'password-reset')
    service.confirm(data)
    response = Response(status_code=204, headers={'Cache-Control':'no-store'})
    response.delete_cookie(COOKIE_NAME, path='/')
    return response


@router.post('/password/change', status_code=204, dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def change_password(data: InitialPasswordRequest, request: Request, service: RecoveryService = Depends(get_recovery)) -> Response:
    """已登录用户修改个人密码，改密后需要重新登录。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        request: 当前 HTTP 请求。
        service: 路由使用的业务服务。

    Returns:
        业务操作对应的 HTTP 响应，包含接口所需的状态码和响应头。
    """
    request.app.state.login_limiter.check(request.client.host if request.client else 'unknown', 'password-change')
    service.change(request.cookies.get(COOKIE_NAME, ''), data)
    response = Response(status_code=204, headers={'Cache-Control':'no-store'})
    response.delete_cookie(COOKIE_NAME, path='/')
    return response
