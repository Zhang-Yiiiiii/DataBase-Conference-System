"""提供会议门户的 HTTP 接口。"""

from datetime import datetime

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response

from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.portal.schemas import (
    OrganizationInput, OrganizationList, PublicationInput, PublicationStatus, PublicConference, PublicConferenceList,
)
from app.modules.portal.service import PortalService
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix="/api", tags=["会议门户"])


def get_portal_service(request: Request) -> PortalService:
    """获取供公开浏览和管理维护使用的会议门户服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.portal_service


def set_version(response: Response, updated_at: datetime) -> None:
    """将当前会议版本写入 ETag，并禁止缓存管理资料。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        updated_at: 该记录最近一次保存的时间。
    """
    response.headers["ETag"] = f'"{updated_at.isoformat()}"'
    response.headers["Cache-Control"] = "no-store"


@router.get("/manage/conferences/{conference_id}/organizations", response_model=OrganizationList)
def list_organizations(
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: PortalService = Depends(get_portal_service),
) -> OrganizationList:
    """会议管理员查看主办及协办单位和当前编辑版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前会议的主办与协办单位列表及其共享编辑版本。
    """
    result = service.get_organizations(conference_id, user["id"])
    set_version(response, result.updated_at)
    return result


@router.post("/manage/conferences/{conference_id}/organizations", response_model=OrganizationList, status_code=201,
             dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def create_organization(
    data: OrganizationInput, response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias="If-Match"),
    user: SessionUser = Depends(get_current_user),
    service: PortalService = Depends(get_portal_service),
) -> OrganizationList:
    """会议管理员为指定会议新增一个主办或协办单位。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前会议的主办与协办单位列表及其共享编辑版本。
    """
    result = service.save_organization(conference_id, user["id"], data, expected_etag)
    set_version(response, result.updated_at)
    return result


@router.put("/manage/conferences/{conference_id}/organizations/{organization_id}", response_model=OrganizationList,
            dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def update_organization(
    data: OrganizationInput, response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    organization_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias="If-Match"),
    user: SessionUser = Depends(get_current_user),
    service: PortalService = Depends(get_portal_service),
) -> OrganizationList:
    """会议管理员修改指定主办或协办单位的展示信息。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        organization_id: 目标主办或协办单位的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前会议的主办与协办单位列表及其共享编辑版本。
    """
    result = service.save_organization(conference_id, user["id"], data, expected_etag, organization_id)
    set_version(response, result.updated_at)
    return result


@router.delete("/manage/conferences/{conference_id}/organizations/{organization_id}", response_model=OrganizationList,
               dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def delete_organization(
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    organization_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias="If-Match"),
    user: SessionUser = Depends(get_current_user),
    service: PortalService = Depends(get_portal_service),
) -> OrganizationList:
    """会议管理员从指定会议移除一个主办或协办单位。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        organization_id: 目标主办或协办单位的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前会议的主办与协办单位列表及其共享编辑版本。
    """
    result = service.delete_organization(conference_id, user["id"], organization_id, expected_etag)
    set_version(response, result.updated_at)
    return result


@router.get("/manage/conferences/{conference_id}/publication", response_model=PublicationStatus)
def get_publication(
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: PortalService = Depends(get_portal_service),
) -> PublicationStatus:
    """会议管理员查看发布状态及发布前待补齐的资料。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        会议的当前发布状态及提交发布前仍缺失的资料。
    """
    result = service.get_publication(conference_id, user["id"])
    set_version(response, result.updated_at)
    return result


@router.post("/manage/conferences/{conference_id}/publication", response_model=PublicationStatus,
             dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def set_publication(
    data: PublicationInput, response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias="If-Match"),
    user: SessionUser = Depends(get_current_user),
    service: PortalService = Depends(get_portal_service),
) -> PublicationStatus:
    """会议管理员发布或下架指定会议的公开门户。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        会议的当前发布状态及提交发布前仍缺失的资料。
    """
    result = service.set_publication(conference_id, user["id"], data.is_published, expected_etag)
    set_version(response, result.updated_at)
    return result


@router.get("/conferences", response_model=PublicConferenceList)
def list_public_conferences(
    response: Response,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    service: PortalService = Depends(get_portal_service),
) -> PublicConferenceList:
    """访客分页浏览已经发布的会议及其简要介绍。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        service: 路由使用的业务服务。

    Returns:
        访客可浏览的公开会议列表及分页信息。
    """
    response.headers["Cache-Control"] = "no-store"
    return service.list_public(page, page_size)


@router.get("/conferences/{conference_id}", response_model=PublicConference)
def get_public_conference(
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    service: PortalService = Depends(get_portal_service),
) -> PublicConference:
    """访客读取路径指定的已发布会议，下架后接口返回 404。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        service: 路由使用的业务服务。

    Returns:
        访客可查看的会议介绍、征文、组织单位和阶段日期。
    """
    response.headers["Cache-Control"] = "no-store"
    return service.get_public(conference_id)
