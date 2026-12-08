from typing import Literal

from fastapi import APIRouter, Depends, File, Header, Path, Query, Request, Response, UploadFile

from app.core.errors import BusinessError
from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.files.routes import require_upload_origin
from app.modules.files.schemas import FileUploaded
from app.modules.portal.content_schemas import (
    Announcement,
    AnnouncementForm,
    Member,
    MemberForm,
    PublicMember,
    Resource,
    ResourceForm,
)
from app.modules.portal.content_service import ContentService

router = APIRouter(prefix='/api', tags=['公告资料与成员'])


def get_service(request: Request, response: Response) -> ContentService:
    """取得内容服务，并禁止缓存登录相关资料。"""
    response.headers['Cache-Control'] = 'no-store'
    return request.app.state.content_service


@router.post(
    '/manage/conferences/{conference_id}/files/portal/{kind}',
    response_model=FileUploaded,
    status_code=201,
    dependencies=[Depends(require_upload_origin), Depends(require_csrf)],
)
def upload(
    kind: Literal['announcement', 'resource'],
    file: UploadFile = File(),
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> FileUploaded:
    """上传公告PDF或公开下载资料，单份最多10MB。"""
    return service.upload(conference_id, user['id'], file.filename, file.file, kind)


# ---------------------------------------------------------------------------
# 会议公告（管理端 & 公开端）
# ---------------------------------------------------------------------------

@router.get(
    '/manage/conferences/{conference_id}/announcements',
    response_model=list[Announcement],
)
def list_announcements(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> list[Announcement]:
    """管理员读取列表。"""
    return service.announcements(conference_id, user['id'])


@router.get(
    '/manage/conferences/{conference_id}/announcements/{item_id}',
    response_model=Announcement,
)
def read_announcements(
    response: Response,
    item_id: int = Path(ge=1, le=9223372036854775807),
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Announcement:
    """读取详情，同时返回编辑版本。"""
    # 在本会议公告列表中按编号查找目标项
    item = next(
        (item for item in service.announcements(conference_id, user['id']) if item.id == str(item_id)),
        None,
    )
    if item is None:
        raise BusinessError('CONTENT_NOT_FOUND', '资料不存在', 404)

    response.headers['ETag'] = item.etag  # 返回乐观锁版本，供后续编辑/删除携带
    return item


@router.post(
    '/manage/conferences/{conference_id}/announcements',
    response_model=Announcement,
    status_code=201,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def create_announcements(
    data: AnnouncementForm,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Announcement:
    """新增内容，发布条件由服务和表单校验。"""
    result = service.save_announcements(conference_id, user['id'], data)
    response.headers['ETag'] = result.etag
    return result


@router.put(
    '/manage/conferences/{conference_id}/announcements/{item_id}',
    response_model=Announcement,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def update_announcements(
    data: AnnouncementForm,
    response: Response,
    item_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Announcement:
    """按读取时的版本保存修改。"""
    result = service.save_announcements(
        conference_id,
        user['id'],
        data,
        item_id,
        expected_etag,
    )
    response.headers['ETag'] = result.etag
    return result


@router.delete(
    '/manage/conferences/{conference_id}/announcements/{item_id}',
    status_code=204,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def delete_announcements(
    item_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> None:
    """删除资料及其关联。"""
    service.delete_announcements(conference_id, user['id'], item_id, expected_etag)


@router.get(
    '/conferences/{conference_id}/announcements',
    response_model=list[Announcement],
    response_model_exclude={'__all__': {'etag'}},
)
def public_announcements(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    scope: Literal['current', 'history'] = Query(default='current'),
    service: ContentService = Depends(get_service),
) -> list[Announcement]:
    """读取已发布资料，公告可选择当前或历史。"""
    return service.public(conference_id, scope)[0]


@router.get(
    '/conferences/{conference_id}/announcements/{item_id}',
    response_model=Announcement,
    response_model_exclude={'etag'},
)
def public_announcements_detail(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    item_id: int = Path(ge=1, le=9223372036854775807),
    service: ContentService = Depends(get_service),
) -> Announcement:
    """详情支持当前与历史公告，未来或下架内容不返回。"""
    # 合并当前与历史公开公告集合，避免未生效或已下架公告泄露
    items = service.public(conference_id)[0]
    items += service.public(conference_id, 'history')[0]
    item = next((item for item in items if item.id == str(item_id)), None)
    if item is None:
        raise BusinessError('CONTENT_NOT_FOUND', '资料不存在或未公开', 404)

    return item


# ---------------------------------------------------------------------------
# 公开资料（管理端 & 公开端）
# ---------------------------------------------------------------------------

@router.get(
    '/manage/conferences/{conference_id}/resources',
    response_model=list[Resource],
)
def list_resources(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> list[Resource]:
    """管理员读取列表。"""
    return service.resources(conference_id, user['id'])


@router.get(
    '/manage/conferences/{conference_id}/resources/{item_id}',
    response_model=Resource,
)
def read_resources(
    response: Response,
    item_id: int = Path(ge=1, le=9223372036854775807),
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Resource:
    """读取详情，同时返回编辑版本。"""
    item = next(
        (item for item in service.resources(conference_id, user['id']) if item.id == str(item_id)),
        None,
    )
    if item is None:
        raise BusinessError('CONTENT_NOT_FOUND', '资料不存在', 404)

    response.headers['ETag'] = item.etag
    return item


@router.post(
    '/manage/conferences/{conference_id}/resources',
    response_model=Resource,
    status_code=201,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def create_resources(
    data: ResourceForm,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Resource:
    """新增内容，发布条件由服务和表单校验。"""
    result = service.save_resources(conference_id, user['id'], data)
    response.headers['ETag'] = result.etag
    return result


@router.put(
    '/manage/conferences/{conference_id}/resources/{item_id}',
    response_model=Resource,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def update_resources(
    data: ResourceForm,
    response: Response,
    item_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Resource:
    """按读取时的版本保存修改。"""
    result = service.save_resources(
        conference_id,
        user['id'],
        data,
        item_id,
        expected_etag,
    )
    response.headers['ETag'] = result.etag
    return result


@router.delete(
    '/manage/conferences/{conference_id}/resources/{item_id}',
    status_code=204,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def delete_resources(
    item_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> None:
    """删除资料及其关联。"""
    service.delete_resources(conference_id, user['id'], item_id, expected_etag)


@router.get(
    '/conferences/{conference_id}/resources',
    response_model=list[Resource],
    response_model_exclude={'__all__': {'etag'}},
)
def public_resources(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    scope: Literal['current', 'history'] = Query(default='current'),
    service: ContentService = Depends(get_service),
) -> list[Resource]:
    """读取已发布资料，公告可选择当前或历史。"""
    return service.public(conference_id, scope)[1]


@router.get(
    '/conferences/{conference_id}/resources/{item_id}',
    response_model=Resource,
    response_model_exclude={'etag'},
)
def public_resources_detail(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    item_id: int = Path(ge=1, le=9223372036854775807),
    service: ContentService = Depends(get_service),
) -> Resource:
    """详情支持当前与历史公告，未来或下架内容不返回。"""
    items = service.public(conference_id)[1]
    item = next((item for item in items if item.id == str(item_id)), None)
    if item is None:
        raise BusinessError('CONTENT_NOT_FOUND', '资料不存在或未公开', 404)

    return item


# ---------------------------------------------------------------------------
# 组委会成员（管理端 & 公开端）
# ---------------------------------------------------------------------------

@router.get(
    '/manage/conferences/{conference_id}/members',
    response_model=list[Member],
)
def list_members(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> list[Member]:
    """管理员读取列表。"""
    return service.members(conference_id, user['id'])


@router.get(
    '/manage/conferences/{conference_id}/members/{item_id}',
    response_model=Member,
)
def read_members(
    response: Response,
    item_id: int = Path(ge=1, le=9223372036854775807),
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Member:
    """读取详情，同时返回编辑版本。"""
    item = next(
        (item for item in service.members(conference_id, user['id']) if item.id == str(item_id)),
        None,
    )
    if item is None:
        raise BusinessError('CONTENT_NOT_FOUND', '资料不存在', 404)

    response.headers['ETag'] = item.etag
    return item


@router.post(
    '/manage/conferences/{conference_id}/members',
    response_model=Member,
    status_code=201,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def create_members(
    data: MemberForm,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Member:
    """新增内容，发布条件由服务和表单校验。"""
    result = service.save_members(conference_id, user['id'], data)
    response.headers['ETag'] = result.etag
    return result


@router.put(
    '/manage/conferences/{conference_id}/members/{item_id}',
    response_model=Member,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def update_members(
    data: MemberForm,
    response: Response,
    item_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Member:
    """按读取时的版本保存修改。"""
    result = service.save_members(
        conference_id,
        user['id'],
        data,
        item_id,
        expected_etag,
    )
    response.headers['ETag'] = result.etag
    return result


@router.delete(
    '/manage/conferences/{conference_id}/members/{item_id}',
    status_code=204,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def delete_members(
    item_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> None:
    """删除资料及其关联。"""
    service.delete_members(conference_id, user['id'], item_id, expected_etag)


@router.get(
    '/conferences/{conference_id}/members',
    response_model=list[PublicMember],
    response_model_exclude={'__all__': {'etag'}},
)
def public_members(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    scope: Literal['current', 'history'] = Query(default='current'),
    service: ContentService = Depends(get_service),
) -> list[PublicMember]:
    """读取已发布资料，公告可选择当前或历史。"""
    return service.public(conference_id, scope)[2]


@router.get(
    '/conferences/{conference_id}/members/{item_id}',
    response_model=PublicMember,
    response_model_exclude={'etag'},
)
def public_members_detail(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    item_id: int = Path(ge=1, le=9223372036854775807),
    service: ContentService = Depends(get_service),
) -> PublicMember:
    """详情支持当前与历史公告，未来或下架内容不返回。"""
    items = service.public(conference_id)[2]
    item = next((item for item in items if item.id == str(item_id)), None)
    if item is None:
        raise BusinessError('CONTENT_NOT_FOUND', '资料不存在或未公开', 404)

    return item
