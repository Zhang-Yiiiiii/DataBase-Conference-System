from fastapi import APIRouter, Depends, Request, Response
from app.modules.auth.dependencies import COOKIE_NAME, require_csrf, require_json_origin
from app.modules.auth.schemas import RegisterRequest, RegisterResponse, InitialPasswordRequest
from app.modules.auth.recovery import RecoveryService, ResetConfirm

router = APIRouter(prefix='/api/auth', tags=['密码管理'])


def get_recovery(request: Request, response: Response) -> RecoveryService:
    """读取密码服务，密码相关响应不缓存。"""
    response.headers['Cache-Control'] = 'no-store'
    return request.app.state.recovery_service


@router.post('/password-reset/request', status_code=202, dependencies=[Depends(require_json_origin)])
def request_reset(data: RegisterRequest, request: Request, service: RecoveryService = Depends(get_recovery)) -> RegisterResponse:
    """申请重置链接，统一回复并沿用注册来源限流。"""
    request.app.state.registration_limiter.check(request.client.host if request.client else 'unknown')
    service.request(str(data.email))
    return RegisterResponse(message='申请已受理，如邮箱已注册且符合发送条件，请查收重置邮件')


@router.post('/password-reset/confirm', status_code=204, dependencies=[Depends(require_json_origin)])
def confirm_reset(data: ResetConfirm, request: Request, service: RecoveryService = Depends(get_recovery)) -> Response:
    """提交邮件中的令牌和新密码，成功后清除浏览器会话。"""
    request.app.state.login_limiter.check(request.client.host if request.client else 'unknown', 'password-reset')
    service.confirm(data)
    response = Response(status_code=204, headers={'Cache-Control':'no-store'})
    response.delete_cookie(COOKIE_NAME, path='/')
    return response


@router.post('/password/change', status_code=204, dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def change_password(data: InitialPasswordRequest, request: Request, service: RecoveryService = Depends(get_recovery)) -> Response:
    """登录后修改密码，成功后要求重新登录。"""
    request.app.state.login_limiter.check(request.client.host if request.client else 'unknown', 'password-change')
    service.change(request.cookies.get(COOKIE_NAME, ''), data)
    response = Response(status_code=204, headers={'Cache-Control':'no-store'})
    response.delete_cookie(COOKIE_NAME, path='/')
    return response
