from typing import Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response

from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.registrations.schemas import (
    ManagedRegistrationForm,
    RegistrationDetail,
    RegistrationForm,
    RegistrationPage,
)
from app.modules.registrations.service import RegistrationService

router = APIRouter(prefix='/api', tags=['参会报名'])


def get_service(request: Request, response: Response) -> RegistrationService:
    """取得报名服务，个人名单不使用缓存。"""
    response.headers['Cache-Control'] = 'no-store'
    return request.app.state.registration_service


def respond(
    response: Response,
    result: tuple[RegistrationDetail, str],
) -> RegistrationDetail:
    """返回报名及其版本，后续保存携带If-Match。"""
    response.headers['ETag'] = result[1]
    return result[0]


# ---------------------------------------------------------------------------
# 参会者本人报名接口
# ---------------------------------------------------------------------------

@router.get(
    '/conferences/{conference_id}/me/registration',
    response_model=RegistrationDetail,
)
def read(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> RegistrationDetail:
    """本人读取报名表，未报名也返回会议日期和可操作状态。"""
    return respond(response, service.process(conference_id, user['id']))


@router.put(
    '/conferences/{conference_id}/me/registration',
    response_model=RegistrationDetail,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def save(
    data: RegistrationForm,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> RegistrationDetail:
    """本人报名、修改或取消后恢复。"""
    return respond(
        response,
        service.process(conference_id, user['id'], data, expected_etag),
    )


@router.delete(
    '/conferences/{conference_id}/me/registration',
    status_code=204,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def cancel(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> None:
    """窗口内取消本人报名，记录保留。"""
    service.process(
        conference_id,
        user['id'],
        expected_etag=expected_etag,
        cancel=True,
    )


@router.get('/me/registrations', response_model=RegistrationPage)
def mine(
    page: int = Query(default=1, ge=1, le=1000000),
    page_size: int = Query(default=10, ge=1, le=100),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> RegistrationPage:
    """分页查看本人报名，包含取消及已下架会议的原有记录。"""
    return service.list_records(user['id'], page, page_size)


# ---------------------------------------------------------------------------
# 会议管理员报名管理接口
# ---------------------------------------------------------------------------

@router.get(
    '/manage/conferences/{conference_id}/registrations',
    response_model=RegistrationPage,
)
def managed(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    status: Literal['', 'active', 'cancelled'] = Query(default=''),
    page: int = Query(default=1, ge=1, le=1000000),
    page_size: int = Query(default=10, ge=1, le=100),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> RegistrationPage:
    """管理员筛选和分页查看本会议报名，显示全部有效人数。"""
    return service.list_records(user['id'], page, page_size, conference_id, status)


@router.get('/manage/conferences/{conference_id}/registrations/export')
def export(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    status: Literal['', 'active', 'cancelled'] = Query(default=''),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> Response:
    """按筛选条件下载报名CSV，下载与列表使用同一权限范围。"""
    return Response(
        service.export(conference_id, user['id'], status),
        media_type='text/csv',
        headers={
            'Content-Disposition': f'attachment; filename="registrations-{conference_id}.csv"',
            'Cache-Control': 'no-store',
        },
    )


@router.get(
    '/manage/conferences/{conference_id}/registrations/{user_id}',
    response_model=RegistrationDetail,
)
def detail(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> RegistrationDetail:
    """管理员读取指定报名及编辑版本。"""
    return respond(
        response,
        service.process(conference_id, user_id, admin_id=user['id']),
    )


@router.put(
    '/manage/conferences/{conference_id}/registrations/{user_id}',
    response_model=RegistrationDetail,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def update(
    data: ManagedRegistrationForm,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> RegistrationDetail:
    """管理员代改已有报名，截止后仍可处理联系资料和取消状态。"""
    # 拆离管理员专属的 status 字段，其余联系与参会信息按通用报名表校验
    form = RegistrationForm.model_validate(data.model_dump(exclude={'status'}))
    return respond(
        response,
        service.process(
            conference_id,
            user_id,
            form,
            expected_etag,
            admin_id=user['id'],
            status=data.status,
        ),
    )
