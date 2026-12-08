from fastapi import APIRouter, Depends, Header, Path, Request, Response

from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.schedule.schemas import PublicEvent, ScheduleEvent, ScheduleForm, ScheduleList
from app.modules.schedule.service import ScheduleService

router = APIRouter(prefix='/api', tags=['会议日程'])


def get_service(request: Request, response: Response) -> ScheduleService:
    """取得日程服务，避免缓存导致下架后继续展示。"""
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
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ScheduleService = Depends(get_service),
) -> ScheduleList:
    """管理员查询日程及报告选择项。"""
    return service.list_managed(conference_id, user['id'])


@router.get(
    '/manage/conferences/{conference_id}/schedule-events/{event_id}',
    response_model=ScheduleEvent,
)
def read(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    event_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ScheduleService = Depends(get_service),
) -> ScheduleEvent:
    """读取待编辑活动及ETag。"""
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
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ScheduleService = Depends(get_service),
) -> ScheduleEvent:
    """新增活动，冲突时返回409并保留原有安排。"""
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
    conference_id: int = Path(ge=1, le=9223372036854775807),
    event_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ScheduleService = Depends(get_service),
) -> ScheduleEvent:
    """修改活动时间、地点或发布状态，携带读取时的版本。"""
    result = service.save(conference_id, user['id'], data, event_id, expected_etag)
    response.headers['ETag'] = result.etag
    return result


@router.delete(
    '/manage/conferences/{conference_id}/schedule-events/{event_id}',
    status_code=204,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def delete(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    event_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ScheduleService = Depends(get_service),
) -> None:
    """删除本会议指定活动。"""
    service.delete(conference_id, user['id'], event_id, expected_etag)


# ---------------------------------------------------------------------------
# 日程公开展示接口
# ---------------------------------------------------------------------------

@router.get(
    '/conferences/{conference_id}/schedule-events',
    response_model=list[PublicEvent],
)
def public(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    service: ScheduleService = Depends(get_service),
) -> list[PublicEvent]:
    """公开会议日程，按开始时间排序。"""
    return service.public(conference_id)


@router.get(
    '/conferences/{conference_id}/schedule-events/{event_id}',
    response_model=PublicEvent,
)
def public_detail(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    event_id: int = Path(ge=1, le=9223372036854775807),
    service: ScheduleService = Depends(get_service),
) -> PublicEvent:
    """公开单个活动，不返回内部账号编号及编辑版本。"""
    return service.public(conference_id, event_id)[0]
