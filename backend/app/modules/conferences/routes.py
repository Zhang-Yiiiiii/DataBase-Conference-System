"""提供会议管理的 HTTP 接口。"""

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response

from app.modules.auth.dependencies import get_platform_admin, get_current_user
from app.modules.auth.types import SessionUser
from app.modules.conferences.schemas import ConferenceCreate, ConferenceResponse, ConferenceListResponse, ConferenceUpdate, ConferenceDetail
from app.modules.conferences.schemas import ConferenceTimeline, ConferenceTimelineUpdate
from app.modules.conferences.service import ConferenceService
from app.modules.auth.dependencies import require_json_origin, require_csrf
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix="/api", tags=["会议管理"])

def get_conference_service(request: Request) -> ConferenceService:
    """从当前请求所属应用中取得会议服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.conference_service


@router.get("/manage/conferences/{conference_id}/timeline", response_model=ConferenceTimeline)
def get_conference_timeline(
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ConferenceService = Depends(get_conference_service),
) -> ConferenceTimeline:
    """会议管理员查看指定会议的各阶段时间配置。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        供管理端展示和编辑的会议各阶段时间配置。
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias="If-Match"),
    user: SessionUser = Depends(get_current_user),
    service: ConferenceService = Depends(get_conference_service),
) -> ConferenceTimeline:
    """会议管理员保存各阶段时间并取得新的配置版本。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        保存后的各阶段时间配置以及当前编辑版本。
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
    """平台管理员创建会议并指定会议管理员。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        新建会议的编号及已关联的管理员资料。
    """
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
    """当前用户分页查看自己负责管理的全部会议。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前账号负责的会议列表及分页信息。
    """
    result = service.list_managed(user["id"], page, page_size)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/manage/conferences/{conference_id}", response_model=ConferenceDetail)
def get_conference_details(
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ConferenceService = Depends(get_conference_service),
) -> ConferenceDetail:
    """会议管理员查看指定会议的基础资料及编辑版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        会议名称、会务信息、征文和当前编辑版本。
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias="If-Match"),
    user: SessionUser = Depends(get_current_user),
    service: ConferenceService = Depends(get_conference_service),
) -> ConferenceDetail:
    """会议管理员修改会议的介绍、征文和会务资料。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        供界面展示的业务详情和当前可执行的操作。
    """
    result = service.update_details(conference_id, user["id"], data, expected_etag)
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = f'"{result.updated_at.isoformat()}"'
    return result
