"""定义平台会议管理的 HTTP 接口。"""

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response
from app.modules.auth.dependencies import get_platform_admin, require_json_origin, require_csrf
from app.modules.auth.types import SessionUser
from app.modules.conferences.platform import AdminForm, PlatformConference, PlatformPage, PlatformService
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api/platform/conferences', tags=['平台会议管理'])


def get_service(request: Request, response: Response) -> PlatformService:
    """取得平台会议服务，管理资料不缓存。

    Args:
        request: 当前 HTTP 请求。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    response.headers['Cache-Control'] = 'no-store'
    return request.app.state.platform_service


@router.get('', response_model=PlatformPage)
def list_conferences(page: int = Query(default=1, ge=1), page_size: int = Query(default=10, ge=1, le=100),
                     q: str = Query(default='', max_length=200), user: SessionUser = Depends(get_platform_admin),
                     service: PlatformService = Depends(get_service)) -> PlatformPage:
    """平台管理员检索全部会议，包括未发布会议。

    Args:
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        q: 按页面检索条件输入的查询词。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前页记录、匹配总数和分页信息。
    """
    return service.list_conferences(page, page_size, q)


@router.put('/{conference_id}/admins', response_model=PlatformConference, dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def set_admins(data: AdminForm, response: Response, conference_id: int = Path(ge=1, le=MAX_BIGINT),
               expected_etag: str = Header(alias='If-Match'), user: SessionUser = Depends(get_platform_admin),
               service: PlatformService = Depends(get_service)) -> PlatformConference:
    """平台管理员重新指定会议的完整管理员名单。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前的会议资料、发布状态和负责管理的账号列表。
    """
    result = service.set_admins(conference_id, data, expected_etag)
    response.headers['ETag'] = result.etag
    return result


@router.delete('/{conference_id}', status_code=204, dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def delete_conference(conference_id: int = Path(ge=1, le=MAX_BIGINT), expected_etag: str = Header(alias='If-Match'),
                      user: SessionUser = Depends(get_platform_admin), service: PlatformService = Depends(get_service)) -> None:
    """删除从未发布且没有业务记录的空会议。

    Args:
        conference_id: 目标会议的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。
    """
    service.delete(conference_id, expected_etag)
