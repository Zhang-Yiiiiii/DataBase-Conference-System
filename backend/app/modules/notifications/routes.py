"""提供站内消息与业务邮件的 HTTP 接口。"""

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.notifications.inbox import InboxService, Message, MessagePage
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api/me/notifications', tags=['站内消息'])


def get_inbox_service(request: Request) -> InboxService:
    """获取供登录用户读取和标记消息的收件箱服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.inbox_service


@router.get('', response_model=MessagePage)
def list_messages(response: Response, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                  user: SessionUser = Depends(get_current_user), service: InboxService = Depends(get_inbox_service)) -> MessagePage:
    """分页读取本人消息及全部未读数量。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前页站内消息、匹配总数及未读消息数量。
    """
    response.headers['Cache-Control'] = 'no-store'
    return service.list_messages(user['id'], page, page_size)


@router.post('/{message_id}/read', response_model=Message, dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def mark_read(response: Response, message_id: int = Path(ge=1, le=MAX_BIGINT),
              user: SessionUser = Depends(get_current_user), service: InboxService = Depends(get_inbox_service)) -> Message:
    """标记本人消息已读，保留第一次阅读的时间。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        message_id: 需要标记或引用的站内消息编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        关联账号可以查看的通知内容及其阅读状态。
    """
    response.headers['Cache-Control'] = 'no-store'
    return service.mark_read(user['id'], message_id)
