"""定义业务邮件管理的 HTTP 接口。"""

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from app.modules.auth.dependencies import get_current_user, require_json_origin, require_csrf
from app.modules.auth.types import SessionUser
from app.modules.notifications.mail_management import MailPage, MailStatus, MailManagementService
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api/manage/conferences/{conference_id}/mail-tasks', tags=['业务邮件管理'])


def get_service(request: Request, response: Response) -> MailManagementService:
    """获取业务邮件管理服务，响应不缓存。

    Args:
        request: 当前 HTTP 请求。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    response.headers['Cache-Control'] = 'no-store'
    return request.app.state.mail_management_service


@router.get('', response_model=MailPage)
def list_tasks(conference_id: int = Path(ge=1, le=MAX_BIGINT), page: int = Query(default=1, ge=1),
               page_size: int = Query(default=10, ge=1, le=100), status: MailStatus | None = None,
               user: SessionUser = Depends(get_current_user), service: MailManagementService = Depends(get_service)) -> MailPage:
    """会议管理员按投递状态筛选本会议的业务邮件。

    Args:
        conference_id: 目标会议的编号。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        status: 记录所处的业务状态。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前页邮件任务及符合筛选条件的任务总数。
    """
    return service.list_tasks(conference_id, user['id'], page, page_size, status)


@router.post('/{task_id}/retry', status_code=204, dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def retry(conference_id: int = Path(ge=1, le=MAX_BIGINT), task_id: int = Path(ge=1, le=MAX_BIGINT),
          user: SessionUser = Depends(get_current_user), service: MailManagementService = Depends(get_service)) -> None:
    """重新排队有效的失败邮件，页面成功提示表示已排队。

    Args:
        conference_id: 目标会议的编号。
        task_id: 目标审稿任务的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。
    """
    service.retry(conference_id, user['id'], task_id)
