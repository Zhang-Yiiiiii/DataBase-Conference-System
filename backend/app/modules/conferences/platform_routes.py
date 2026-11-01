from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response
from app.modules.auth.dependencies import get_platform_admin, require_json_origin, require_csrf
from app.modules.auth.types import SessionUser
from app.modules.conferences.platform import AdminForm, PlatformConference, PlatformPage, PlatformService

router = APIRouter(prefix='/api/platform/conferences',tags=['平台会议管理'])


def get_service(request: Request, response: Response) -> PlatformService:
    """取得平台会议服务，管理资料不缓存。"""
    response.headers['Cache-Control'] = 'no-store'
    return request.app.state.platform_service


@router.get('',response_model=PlatformPage)
def list_conferences(page: int = Query(default=1,ge=1), page_size: int = Query(default=10,ge=1,le=100),
                     q: str = Query(default='',max_length=200), user: SessionUser = Depends(get_platform_admin),
                     service: PlatformService = Depends(get_service)) -> PlatformPage:
    """平台管理员检索全部会议，包括未发布会议。"""
    return service.list_conferences(page,page_size,q)


@router.put('/{conference_id}/admins',response_model=PlatformConference,dependencies=[Depends(require_json_origin),Depends(require_csrf)])
def set_admins(data: AdminForm, response: Response, conference_id: int = Path(ge=1,le=9223372036854775807),
               expected_etag: str = Header(alias='If-Match'), user: SessionUser = Depends(get_platform_admin),
               service: PlatformService = Depends(get_service)) -> PlatformConference:
    """传入完整管理员集合，至少保留一人。"""
    result = service.set_admins(conference_id,data,expected_etag)
    response.headers['ETag'] = result.etag
    return result


@router.delete('/{conference_id}',status_code=204,dependencies=[Depends(require_json_origin),Depends(require_csrf)])
def delete_conference(conference_id: int = Path(ge=1,le=9223372036854775807), expected_etag: str = Header(alias='If-Match'),
                      user: SessionUser = Depends(get_platform_admin), service: PlatformService = Depends(get_service)) -> None:
    """删除从未发布且没有业务记录的空会议。"""
    service.delete(conference_id,expected_etag)
