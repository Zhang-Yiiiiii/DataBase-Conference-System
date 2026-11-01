from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response

from app.modules.auth.dependencies import get_platform_admin, get_current_user
from app.modules.auth.types import SessionUser
from app.modules.conferences.schemas import ConferenceCreate, ConferenceResponse, ConferenceListResponse, ConferenceUpdate, ConferenceDetail
from app.modules.conferences.schemas import ConferenceTimeline, ConferenceTimelineUpdate
from app.modules.conferences.service import ConferenceService
from app.modules.auth.dependencies import require_json_origin, require_csrf

router = APIRouter(prefix="/api", tags=["会议管理"])

def get_conference_service(request: Request) -> ConferenceService:
    """从当前请求所属应用中取得会议服务。"""
    return request.app.state.conference_service


@router.get("/manage/conferences/{conference_id}/timeline", response_model=ConferenceTimeline)
def get_conference_timeline(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ConferenceService = Depends(get_conference_service),
) -> ConferenceTimeline:
    """读取会议时间配置，response中返回版本和缓存控制。

    conference_id来自路径，user来自登录会话，service负责会议权限检查。
    """
    result = service.get_timeline(conference_id, user["id"])
    response.headers["ETag"] = f'"{result.updated_at.isoformat()}"'
    response.headers["Cache-Control"] = "no-store"
    return result


@router.put("/manage/conferences/{conference_id}/timeline", response_model=ConferenceTimeline,
            dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def update_conference_timeline(
    data: ConferenceTimelineUpdate,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias="If-Match"),
    user: SessionUser = Depends(get_current_user),
    service: ConferenceService = Depends(get_conference_service),
) -> ConferenceTimeline:
    """接收完整时间配置，返回保存结果与新版本。

    data为请求模型，conference_id为路径编号，expected_etag为If-Match旧版本。
    user为登录用户；service执行检查和保存；response设置响应头。
    """
    result = service.update_timeline(conference_id, user["id"], data, expected_etag)
    response.headers["ETag"] = f'"{result.updated_at.isoformat()}"'
    response.headers["Cache-Control"] = "no-store"
    return result

@router.post(
    "/platform/conferences",
    status_code=201,
    response_model=ConferenceResponse,
    dependencies=[
        Depends(require_json_origin),
        Depends(require_csrf),
    ],
)
def create_conference(data: ConferenceCreate,
                      response: Response,
                      user: SessionUser = Depends(get_platform_admin),
                      service: ConferenceService = Depends(get_conference_service),
                      ) -> ConferenceResponse:
    conference_id = service.create_conference(data)
    response.headers["Cache-Control"] = "no-store"
    return ConferenceResponse(id=str(conference_id))


@router.get("/me/conferences", response_model=ConferenceListResponse)
def list_my_conferences(
    response: Response,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: SessionUser = Depends(get_current_user),
    service: ConferenceService = Depends(get_conference_service),
) -> ConferenceListResponse:
    """返回当前用户负责的会议列表。

    response：用于设置缓存响应头；page、page_size：网址中的分页参数。
    user：依赖取得的当前用户，查询范围使用其编号。
    service：注入的会议服务，无负责会议时返回空列表。
    """
    result = service.list_managed(user["id"], page, page_size)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/manage/conferences/{conference_id}", response_model=ConferenceDetail)
def get_conference_details(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ConferenceService = Depends(get_conference_service),
) -> ConferenceDetail:
    """读取会议资料与ETag版本。

    conference_id来自路径，user来自登录会话，service检查会议权限；response设置响应头。
    """
    result = service.get_details(conference_id, user["id"])
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = f'"{result.updated_at.isoformat()}"'
    return result


@router.put("/manage/conferences/{conference_id}", response_model=ConferenceDetail,
            dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def update_conference_details(
    data: ConferenceUpdate,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias="If-Match"),
    user: SessionUser = Depends(get_current_user),
    service: ConferenceService = Depends(get_conference_service),
) -> ConferenceDetail:
    """保存会议基本资料并返回新版本。

    data是请求表单，conference_id来自路径，expected_etag来自If-Match请求头。
    user为登录用户，service执行权限及版本检查，response设置响应头。
    """
    result = service.update_details(conference_id, user["id"], data, expected_etag)
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = f'"{result.updated_at.isoformat()}"'
    return result
