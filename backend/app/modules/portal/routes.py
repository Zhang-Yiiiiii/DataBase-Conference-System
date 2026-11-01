from datetime import datetime

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response

from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.portal.schemas import (
    OrganizationInput, OrganizationList, PublicationInput, PublicationStatus, PublicConference, PublicConferenceList,
)
from app.modules.portal.service import PortalService

router = APIRouter(prefix="/api", tags=["会议门户"])


def get_portal_service(request: Request) -> PortalService:
    """从当前应用取得门户服务。"""
    return request.app.state.portal_service


def set_version(response: Response, updated_at: datetime) -> None:
    """将当前会议版本写入ETag，并禁止缓存管理资料。"""
    response.headers["ETag"] = f'"{updated_at.isoformat()}"'
    response.headers["Cache-Control"] = "no-store"


@router.get("/manage/conferences/{conference_id}/organizations", response_model=OrganizationList)
def list_organizations(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: PortalService = Depends(get_portal_service),
) -> OrganizationList:
    """读取会议单位。编号来自路径，user来自会话，service检查会议权限，response返回版本。"""
    result = service.get_organizations(conference_id, user["id"])
    set_version(response, result.updated_at)
    return result


@router.post("/manage/conferences/{conference_id}/organizations", response_model=OrganizationList, status_code=201,
             dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def create_organization(
    data: OrganizationInput, response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias="If-Match"),
    user: SessionUser = Depends(get_current_user),
    service: PortalService = Depends(get_portal_service),
) -> OrganizationList:
    """新增单位并返回列表。data为表单，expected_etag为旧版本，user为会话用户。"""
    result = service.save_organization(conference_id, user["id"], data, expected_etag)
    set_version(response, result.updated_at)
    return result


@router.put("/manage/conferences/{conference_id}/organizations/{organization_id}", response_model=OrganizationList,
            dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def update_organization(
    data: OrganizationInput, response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    organization_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias="If-Match"),
    user: SessionUser = Depends(get_current_user),
    service: PortalService = Depends(get_portal_service),
) -> OrganizationList:
    """保存单位资料，两级路径编号限定会议范围，版本来自If-Match，操作人来自会话。"""
    result = service.save_organization(conference_id, user["id"], data, expected_etag, organization_id)
    set_version(response, result.updated_at)
    return result


@router.delete("/manage/conferences/{conference_id}/organizations/{organization_id}", response_model=OrganizationList,
               dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def delete_organization(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    organization_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias="If-Match"),
    user: SessionUser = Depends(get_current_user),
    service: PortalService = Depends(get_portal_service),
) -> OrganizationList:
    """删除本会议单位；编号来自路径，旧版本来自请求头，返回剩余列表和新版本。"""
    result = service.delete_organization(conference_id, user["id"], organization_id, expected_etag)
    set_version(response, result.updated_at)
    return result


@router.get("/manage/conferences/{conference_id}/publication", response_model=PublicationStatus)
def get_publication(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: PortalService = Depends(get_portal_service),
) -> PublicationStatus:
    """读取发布状态及缺失项，service检查会话用户对路径会议的管理权限。"""
    result = service.get_publication(conference_id, user["id"])
    set_version(response, result.updated_at)
    return result


@router.post("/manage/conferences/{conference_id}/publication", response_model=PublicationStatus,
             dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def set_publication(
    data: PublicationInput, response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias="If-Match"),
    user: SessionUser = Depends(get_current_user),
    service: PortalService = Depends(get_portal_service),
) -> PublicationStatus:
    """按data中的目标状态发布或下架，user限定操作人，expected_etag避免旧页面覆盖。"""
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
    """访客分页浏览已发布会议，page/page_size来自查询参数，无需登录。"""
    response.headers["Cache-Control"] = "no-store"
    return service.list_public(page, page_size)


@router.get("/conferences/{conference_id}", response_model=PublicConference)
def get_public_conference(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    service: PortalService = Depends(get_portal_service),
) -> PublicConference:
    """访客读取路径指定的已发布会议，下架后接口返回404。"""
    response.headers["Cache-Control"] = "no-store"
    return service.get_public(conference_id)
