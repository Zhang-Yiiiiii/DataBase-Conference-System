"""提供参会报名的 HTTP 接口。"""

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
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api', tags=['参会报名'])


def get_service(request: Request, response: Response) -> RegistrationService:
    """取得报名服务，个人名单不使用缓存。

    Args:
        request: 当前 HTTP 请求。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    response.headers['Cache-Control'] = 'no-store'
    return request.app.state.registration_service


def respond(
    response: Response,
    result: tuple[RegistrationDetail, str],
) -> RegistrationDetail:
    """返回报名记录和下一次修改要使用的编辑版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        result: 本次提交、校验或检查所得的业务结果。

    Returns:
        报名记录、会议活动日期和当前报名窗口。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> RegistrationDetail:
    """本人读取报名表，未报名也返回会议日期和可操作状态。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        报名记录、会议活动日期和当前报名窗口。
    """
    return respond(response, service.process(conference_id, user['id']))


@router.put(
    '/conferences/{conference_id}/me/registration',
    response_model=RegistrationDetail,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def save(
    data: RegistrationForm,
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> RegistrationDetail:
    """参会者登记、修改或恢复本人在指定会议的报名。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        报名记录、会议活动日期和当前报名窗口。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> None:
    """窗口内取消本人报名，记录保留。

    Args:
        conference_id: 目标会议的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。
    """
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
    """分页查看本人报名，包含取消及已下架会议的原有记录。

    Args:
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前页符合条件的报名记录及相关人数统计。
    """
    return service.list_records(user['id'], page, page_size)


# ---------------------------------------------------------------------------
# 会议管理员报名管理接口
# ---------------------------------------------------------------------------

@router.get(
    '/manage/conferences/{conference_id}/registrations',
    response_model=RegistrationPage,
)
def managed(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    status: Literal['', 'active', 'cancelled'] = Query(default=''),
    page: int = Query(default=1, ge=1, le=1000000),
    page_size: int = Query(default=10, ge=1, le=100),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> RegistrationPage:
    """管理员筛选和分页查看本会议报名，显示全部有效人数。

    Args:
        conference_id: 目标会议的编号。
        status: 记录所处的业务状态。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前页符合条件的报名记录及相关人数统计。
    """
    return service.list_records(user['id'], page, page_size, conference_id, status)


@router.get('/manage/conferences/{conference_id}/registrations/export')
def export(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    status: Literal['', 'active', 'cancelled'] = Query(default=''),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> Response:
    """会议管理员按当前筛选范围下载参会报名名单。

    Args:
        conference_id: 目标会议的编号。
        status: 记录所处的业务状态。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        供会议管理员下载的参会报名 CSV 响应。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> RegistrationDetail:
    """管理员读取指定报名及编辑版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user_id: 目标用户账号的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        报名记录、会议活动日期和当前报名窗口。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: RegistrationService = Depends(get_service),
) -> RegistrationDetail:
    """管理员代改已有报名，截止后仍可处理联系资料和取消状态。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user_id: 目标用户账号的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        供界面展示的业务详情和当前可执行的操作。
    """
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
