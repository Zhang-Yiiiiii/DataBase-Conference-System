from fastapi import APIRouter, Depends, Path, Query, Request, Response
from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.notifications.inbox import InboxService, Message, MessagePage

router = APIRouter(prefix='/api/me/notifications', tags=['站内消息'])


def get_inbox_service(request: Request) -> InboxService:
    """取得当前应用的站内消息服务。"""
    return request.app.state.inbox_service


@router.get('', response_model=MessagePage)
def list_messages(response: Response, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                  user: SessionUser = Depends(get_current_user), service: InboxService = Depends(get_inbox_service)) -> MessagePage:
    """分页读取本人消息及全部未读数量。"""
    response.headers['Cache-Control'] = 'no-store'
    return service.list_messages(user['id'], page, page_size)


@router.post('/{message_id}/read', response_model=Message, dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def mark_read(response: Response, message_id: int = Path(ge=1, le=9223372036854775807),
              user: SessionUser = Depends(get_current_user), service: InboxService = Depends(get_inbox_service)) -> Message:
    """标记本人消息已读，保留第一次阅读的时间。"""
    response.headers['Cache-Control'] = 'no-store'
    return service.mark_read(user['id'], message_id)
