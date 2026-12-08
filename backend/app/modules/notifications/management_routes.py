from fastapi import APIRouter, Depends, Path, Query, Request, Response
from app.modules.auth.dependencies import get_current_user, require_json_origin, require_csrf
from app.modules.auth.types import SessionUser
from app.modules.notifications.management import MailPage, MailStatus, MailManagementService

router = APIRouter(prefix='/api/manage/conferences/{conference_id}/mail-tasks', tags=['业务邮件管理'])


def get_service(request: Request, response: Response) -> MailManagementService:
    """获取业务邮件管理服务，响应不缓存。"""
    response.headers['Cache-Control'] = 'no-store'
    return request.app.state.mail_management_service


@router.get('', response_model=MailPage)
def list_tasks(conference_id: int = Path(ge=1, le=9223372036854775807), page: int = Query(default=1, ge=1),
               page_size: int = Query(default=10, ge=1, le=100), status: MailStatus | None = None,
               user: SessionUser = Depends(get_current_user), service: MailManagementService = Depends(get_service)) -> MailPage:
    """按发送状态筛选本会议邮件。"""
    return service.list_tasks(conference_id, user['id'], page, page_size, status)


@router.post('/{task_id}/retry', status_code=204, dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def retry(conference_id: int = Path(ge=1, le=9223372036854775807), task_id: int = Path(ge=1, le=9223372036854775807),
          user: SessionUser = Depends(get_current_user), service: MailManagementService = Depends(get_service)) -> None:
    """重新排队有效的失败邮件，页面成功提示表示已排队。"""
    service.retry(conference_id, user['id'], task_id)
