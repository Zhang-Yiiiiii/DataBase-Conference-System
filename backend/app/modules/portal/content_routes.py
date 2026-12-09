"""定义公告、下载资料及委员会成员的 HTTP 接口。"""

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
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api', tags=['公告资料与成员'])


def get_service(request: Request, response: Response) -> ContentService:
    """取得内容服务，并禁止缓存登录相关资料。

    Args:
        request: 当前 HTTP 请求。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> FileUploaded:
    """上传公告 PDF 或公开下载资料，单份最多 10 MB。

    Args:
        kind: reviewer 导入审稿人，guest 导入报告嘉宾。
        file: 用户上传的原始文件。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        已上传文件的编号、原始文件名、实际格式及大小。
    """
    return service.upload(conference_id, user['id'], file.filename, file.file, kind)


# ---------------------------------------------------------------------------
# 会议公告（管理端 & 公开端）
# ---------------------------------------------------------------------------

@router.get(
    '/manage/conferences/{conference_id}/announcements',
    response_model=list[Announcement],
)
def list_announcements(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> list[Announcement]:
    """会议管理员查看指定会议的会议公告列表。

    Args:
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        符合业务查询条件的记录列表，无匹配时返回空列表。
    """
    return service.announcements(conference_id, user['id'])


@router.get(
    '/manage/conferences/{conference_id}/announcements/{item_id}',
    response_model=Announcement,
)
def read_announcements(
    response: Response,
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Announcement:
    """会议管理员查看指定公告的详情和当前编辑版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        item_id: 所操作的业务记录编号。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        本会议的公告详情，并在响应头附上当前编辑版本。

    Raises:
        BusinessError: 资料不存在。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Announcement:
    """会议管理员为指定会议新增一条会议公告记录。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        公告标题、正文、发布单位、有效期和附件信息。
    """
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
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Announcement:
    """会议管理员修改指定会议的已有会议公告记录。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        item_id: 所操作的业务记录编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        公告标题、正文、发布单位、有效期和附件信息。
    """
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
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> None:
    """会议管理员移除指定会议中已有的会议公告记录。

    Args:
        item_id: 所操作的业务记录编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。
    """
    service.delete_announcements(conference_id, user['id'], item_id, expected_etag)


@router.get(
    '/conferences/{conference_id}/announcements',
    response_model=list[Announcement],
    response_model_exclude={'__all__': {'etag'}},
)
def public_announcements(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    scope: Literal['current', 'history'] = Query(default='current'),
    service: ContentService = Depends(get_service),
) -> list[Announcement]:
    """访客查看公开会议的当前公告或历史公告列表。

    Args:
        conference_id: 目标会议的编号。
        scope: 选择展示当前公告还是历史公告的筛选范围。
        service: 路由使用的业务服务。

    Returns:
        符合业务查询条件的记录列表，无匹配时返回空列表。
    """
    return service.public(conference_id, scope)[0]


@router.get(
    '/conferences/{conference_id}/announcements/{item_id}',
    response_model=Announcement,
    response_model_exclude={'etag'},
)
def public_announcements_detail(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    service: ContentService = Depends(get_service),
) -> Announcement:
    """访客查看公开会议中已开始生效的公告详情。

    Args:
        conference_id: 目标会议的编号。
        item_id: 所操作的业务记录编号。
        service: 路由使用的业务服务。

    Returns:
        处于可公开范围的公告、有效期和附件引用。

    Raises:
        BusinessError: 资料不存在或未公开。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> list[Resource]:
    """会议管理员查看指定会议的公开下载资料列表。

    Args:
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        符合业务查询条件的记录列表，无匹配时返回空列表。
    """
    return service.resources(conference_id, user['id'])


@router.get(
    '/manage/conferences/{conference_id}/resources/{item_id}',
    response_model=Resource,
)
def read_resources(
    response: Response,
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Resource:
    """会议管理员查看指定下载资料的详情和当前编辑版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        item_id: 所操作的业务记录编号。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        本会议的下载资料详情，并在响应头附上当前编辑版本。

    Raises:
        BusinessError: 资料不存在。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Resource:
    """会议管理员为指定会议新增一条公开下载资料记录。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        下载资料的标题、说明及对应文件引用。
    """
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
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Resource:
    """会议管理员修改指定会议的已有公开下载资料记录。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        item_id: 所操作的业务记录编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        下载资料的标题、说明及对应文件引用。
    """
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
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> None:
    """会议管理员移除指定会议中已有的公开下载资料记录。

    Args:
        item_id: 所操作的业务记录编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。
    """
    service.delete_resources(conference_id, user['id'], item_id, expected_etag)


@router.get(
    '/conferences/{conference_id}/resources',
    response_model=list[Resource],
    response_model_exclude={'__all__': {'etag'}},
)
def public_resources(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    scope: Literal['current', 'history'] = Query(default='current'),
    service: ContentService = Depends(get_service),
) -> list[Resource]:
    """访客查看公开会议当前可查阅的公开下载资料列表。

    Args:
        conference_id: 目标会议的编号。
        scope: 选择展示当前公告还是历史公告的筛选范围。
        service: 路由使用的业务服务。

    Returns:
        符合业务查询条件的记录列表，无匹配时返回空列表。
    """
    return service.public(conference_id, scope)[1]


@router.get(
    '/conferences/{conference_id}/resources/{item_id}',
    response_model=Resource,
    response_model_exclude={'etag'},
)
def public_resources_detail(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    service: ContentService = Depends(get_service),
) -> Resource:
    """访客查看公开会议中可对外展示的下载资料详情。

    Args:
        conference_id: 目标会议的编号。
        item_id: 所操作的业务记录编号。
        service: 路由使用的业务服务。

    Returns:
        已对外发布的下载资料及其可下载文件。

    Raises:
        BusinessError: 资料不存在或未公开。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> list[Member]:
    """会议管理员查看指定会议的主席与委员会成员列表。

    Args:
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        符合业务查询条件的记录列表，无匹配时返回空列表。
    """
    return service.members(conference_id, user['id'])


@router.get(
    '/manage/conferences/{conference_id}/members/{item_id}',
    response_model=Member,
)
def read_members(
    response: Response,
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Member:
    """会议管理员查看指定成员的详情和当前编辑版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        item_id: 所操作的业务记录编号。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        本会议的主席或委员资料，并在响应头附上编辑版本。

    Raises:
        BusinessError: 资料不存在。
    """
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
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Member:
    """会议管理员为指定会议新增一条主席与委员会成员记录。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        主席或委员会成员的职务、简介和主页等展示资料。
    """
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
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> Member:
    """会议管理员修改指定会议的已有主席与委员会成员记录。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        item_id: 所操作的业务记录编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        主席或委员会成员的职务、简介和主页等展示资料。
    """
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
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ContentService = Depends(get_service),
) -> None:
    """会议管理员移除指定会议中已有的主席与委员会成员记录。

    Args:
        item_id: 所操作的业务记录编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。
    """
    service.delete_members(conference_id, user['id'], item_id, expected_etag)


@router.get(
    '/conferences/{conference_id}/members',
    response_model=list[PublicMember],
    response_model_exclude={'__all__': {'etag'}},
)
def public_members(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    scope: Literal['current', 'history'] = Query(default='current'),
    service: ContentService = Depends(get_service),
) -> list[PublicMember]:
    """访客查看公开会议当前可查阅的主席与委员会成员列表。

    Args:
        conference_id: 目标会议的编号。
        scope: 选择展示当前公告还是历史公告的筛选范围。
        service: 路由使用的业务服务。

    Returns:
        符合业务查询条件的记录列表，无匹配时返回空列表。
    """
    return service.public(conference_id, scope)[2]


@router.get(
    '/conferences/{conference_id}/members/{item_id}',
    response_model=PublicMember,
    response_model_exclude={'etag'},
)
def public_members_detail(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    service: ContentService = Depends(get_service),
) -> PublicMember:
    """访客查看公开会议中可对外展示的成员详情。

    Args:
        conference_id: 目标会议的编号。
        item_id: 所操作的业务记录编号。
        service: 路由使用的业务服务。

    Returns:
        公开成员的姓名、职务、个人主页和简介。

    Raises:
        BusinessError: 资料不存在或未公开。
    """
    items = service.public(conference_id)[2]
    item = next((item for item in items if item.id == str(item_id)), None)
    if item is None:
        raise BusinessError('CONTENT_NOT_FOUND', '资料不存在或未公开', 404)

    return item
