"""提供会议日程的 HTTP 接口。"""

from fastapi import APIRouter, Depends, Header, Path, Request, Response

from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.schedule.schemas import PublicEvent, ScheduleEvent, ScheduleForm, ScheduleList
from app.modules.schedule.service import ScheduleService
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api', tags=['会议日程'])


def get_service(request: Request, response: Response) -> ScheduleService:
    """取得日程服务，避免缓存导致下架后继续展示。

    Args:
        request: 当前 HTTP 请求。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    response.headers['Cache-Control'] = 'no-store'
    return request.app.state.schedule_service


# ---------------------------------------------------------------------------
# 日程管理端接口
# ---------------------------------------------------------------------------

@router.get(
    '/manage/conferences/{conference_id}/schedule-events',
    response_model=ScheduleList,
)
def managed(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ScheduleService = Depends(get_service),
) -> ScheduleList:
    """会议管理员查看本会议日程及可排期的报告。

    Args:
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        指定会议的活动列表和可用于排期的报告。
    """
    return service.list_managed(conference_id, user['id'])


@router.get(
    '/manage/conferences/{conference_id}/schedule-events/{event_id}',
    response_model=ScheduleEvent,
)
def read(
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    event_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ScheduleService = Depends(get_service),
) -> ScheduleEvent:
    """会议管理员查看指定日程活动及当前编辑版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        event_id: 目标会议日程活动的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        指定活动的时间、场地、关联报告及发布状态。
    """
    result = service.read(conference_id, user['id'], event_id)
    response.headers['ETag'] = result.etag  # 返回版本标记，供编辑/删除时携带 If-Match
    return result


@router.post(
    '/manage/conferences/{conference_id}/schedule-events',
    response_model=ScheduleEvent,
    status_code=201,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def create(
    data: ScheduleForm,
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ScheduleService = Depends(get_service),
) -> ScheduleEvent:
    """新增活动，冲突时返回 409 并保留原有安排。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        指定活动的时间、场地、关联报告及发布状态。
    """
    result = service.save(conference_id, user['id'], data)
    response.headers['ETag'] = result.etag
    return result


@router.put(
    '/manage/conferences/{conference_id}/schedule-events/{event_id}',
    response_model=ScheduleEvent,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def update(
    data: ScheduleForm,
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    event_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ScheduleService = Depends(get_service),
) -> ScheduleEvent:
    """修改活动时间、地点或发布状态，携带读取时的版本。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        event_id: 目标会议日程活动的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        指定活动的时间、场地、关联报告及发布状态。
    """
    result = service.save(conference_id, user['id'], data, event_id, expected_etag)
    response.headers['ETag'] = result.etag
    return result


@router.delete(
    '/manage/conferences/{conference_id}/schedule-events/{event_id}',
    status_code=204,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def delete(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    event_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ScheduleService = Depends(get_service),
) -> None:
    """会议管理员移除本会议中的一项日程安排。

    Args:
        conference_id: 目标会议的编号。
        event_id: 目标会议日程活动的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。
    """
    service.delete(conference_id, user['id'], event_id, expected_etag)


# ---------------------------------------------------------------------------
# 日程公开展示接口
# ---------------------------------------------------------------------------

@router.get(
    '/conferences/{conference_id}/schedule-events',
    response_model=list[PublicEvent],
)
def public(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    service: ScheduleService = Depends(get_service),
) -> list[PublicEvent]:
    """公开会议日程，按开始时间排序。

    Args:
        conference_id: 目标会议的编号。
        service: 路由使用的业务服务。

    Returns:
        符合业务查询条件的记录列表，无匹配时返回空列表。
    """
    return service.public(conference_id)


@router.get(
    '/conferences/{conference_id}/schedule-events/{event_id}',
    response_model=PublicEvent,
)
def public_detail(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    event_id: int = Path(ge=1, le=MAX_BIGINT),
    service: ScheduleService = Depends(get_service),
) -> PublicEvent:
    """公开单个活动，不返回内部账号编号及编辑版本。

    Args:
        conference_id: 目标会议的编号。
        event_id: 目标会议日程活动的编号。
        service: 路由使用的业务服务。

    Returns:
        访客可查看的日程活动与公开报告信息。
    """
    return service.public(conference_id, event_id)[0]
