"""提供会议专题与报告的 HTTP 接口。"""

from fastapi import APIRouter, Depends, File, Header, Path, Query, Request, Response, UploadFile

from app.core.errors import BusinessError
from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.files.routes import require_upload_origin
from app.modules.files.schemas import FileUploaded
from app.modules.program.schemas import (
    Guest,
    GuestAdded,
    GuestConference,
    GuestCreate,
    GuestPage,
    PublicTalk,
    PublicTopic,
    Talk,
    TalkForm,
    Topic,
    TopicForm,
)
from app.modules.program.service import ProgramService
from app.modules.reviewers.schemas import (
    ReviewerImportData,
    ReviewerProfile,
    ReviewerProfileUpdate,
)
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api', tags=['专题与主题报告'])


def get_service(request: Request, response: Response) -> ProgramService:
    """取得主题报告服务，读写内容不使用缓存。

    Args:
        request: 当前 HTTP 请求。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    response.headers['Cache-Control'] = 'no-store'
    return request.app.state.program_service


# ---------------------------------------------------------------------------
# 嘉宾个人入口 & 嘉宾管理
# ---------------------------------------------------------------------------

@router.get('/me/guest-conferences')
def own_guests(
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> list[GuestConference]:
    """本人嘉宾会议，提供加入审稿身份入口。

    Args:
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        符合业务查询条件的记录列表，无匹配时返回空列表。
    """
    return service.own_guests(user['id'])


@router.post(
    '/conferences/{conference_id}/me/reviewer',
    response_model=ReviewerProfile,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def join_reviewer(
    data: ReviewerProfileUpdate,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> ReviewerProfile:
    """嘉宾本人填写容量和领域后加入审稿身份。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        审稿人在本会议的领域关键词、设定容量和任务占用数量。
    """
    return service.join_reviewer(conference_id, user['id'], data)


@router.get(
    '/manage/conferences/{conference_id}/guests',
    response_model=GuestPage,
)
def guests(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    q: str = Query(default='', max_length=200),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> GuestPage:
    """会议管理员查找本会议的报告嘉宾及关联资料。

    Args:
        conference_id: 目标会议的编号。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        q: 按页面检索条件输入的查询词。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前页报告嘉宾记录及符合搜索条件的嘉宾总数。
    """
    return service.guests(conference_id, user['id'], page, page_size, q)


@router.get(
    '/manage/conferences/{conference_id}/guests/{guest_id}',
    response_model=Guest,
)
def guest_detail(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    guest_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> Guest:
    """管理端读取嘉宾联系方式及报告关联数量。

    Args:
        conference_id: 目标会议的编号。
        guest_id: 目标报告嘉宾的用户编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        指定会议报告嘉宾的基本资料和当前关联报告数量。
    """
    return service.guest_detail(conference_id, user['id'], guest_id)


@router.post(
    '/manage/conferences/{conference_id}/guests',
    response_model=GuestAdded,
    status_code=201,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def add_guest(
    data: GuestCreate,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> GuestAdded:
    """会议管理员为指定会议添加报告嘉宾及其基本资料。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        嘉宾资料，以及本次是否新建账号或会议身份。
    """
    return service.add_guest(conference_id, user['id'], data)


@router.delete(
    '/manage/conferences/{conference_id}/guests/{guest_id}',
    status_code=204,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def delete_guest(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    guest_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> None:
    """会议管理员移除尚未关联报告的指定嘉宾身份。

    Args:
        conference_id: 目标会议的编号。
        guest_id: 目标报告嘉宾的用户编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。
    """
    service.delete_guest(conference_id, user['id'], guest_id)


@router.post(
    '/manage/conferences/{conference_id}/files/slides',
    response_model=FileUploaded,
    status_code=201,
    dependencies=[Depends(require_upload_origin), Depends(require_csrf)],
)
def upload_slides(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    file: UploadFile = File(),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> FileUploaded:
    """上传报告讲稿，支持 10 MB 以内 PPT、PPTX、PDF。

    Args:
        conference_id: 目标会议的编号。
        file: 用户上传的原始文件。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        已上传文件的编号、原始文件名、实际格式及大小。
    """
    return service.upload(conference_id, user['id'], file.filename, file.file)


# ---------------------------------------------------------------------------
# 会议专题（管理端）
# ---------------------------------------------------------------------------

@router.get(
    '/manage/conferences/{conference_id}/topics',
    response_model=list[Topic],
)
def list_topics(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> list[Topic]:
    """会议管理员查看本会议的专题列表及报告计划。

    Args:
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        符合业务查询条件的记录列表，无匹配时返回空列表。
    """
    return service.topics(conference_id, user['id'])


@router.get(
    '/manage/conferences/{conference_id}/topics/{item_id}',
    response_model=Topic,
)
def get_topic(
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> Topic:
    """会议管理员读取专题的展示资料及当前编辑版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        item_id: 所操作的业务记录编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        专题详情，并在响应头附上当前编辑版本。

    Raises:
        BusinessError: 专题不存在。
    """
    item = next(
        (item for item in service.topics(conference_id, user['id']) if item.id == str(item_id)),
        None,
    )
    if item is None:
        raise BusinessError('NOT_FOUND', '专题不存在', 404)

    response.headers['ETag'] = item.etag  # 返回版本标记，用于并发编辑校验
    return item


@router.post(
    '/manage/conferences/{conference_id}/topics',
    response_model=Topic,
    status_code=201,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def create_topic(
    data: TopicForm,
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> Topic:
    """会议管理员为本会议新增专题并设置报告计划。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        专题名称、简介、计划报告数和实际报告数。
    """
    item = service.save_topic(conference_id, user['id'], data)
    response.headers['ETag'] = item.etag
    return item


@router.put(
    '/manage/conferences/{conference_id}/topics/{item_id}',
    response_model=Topic,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def update_topic(
    data: TopicForm,
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> Topic:
    """会议管理员修改专题基本资料和计划报告数量。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        item_id: 所操作的业务记录编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        专题名称、简介、计划报告数和实际报告数。
    """
    item = service.save_topic(
        conference_id,
        user['id'],
        data,
        item_id,
        expected_etag,
    )
    response.headers['ETag'] = item.etag
    return item


@router.delete(
    '/manage/conferences/{conference_id}/topics/{item_id}',
    status_code=204,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def delete_topic(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> None:
    """会议管理员删除未被其他业务引用的会议专题。

    Args:
        conference_id: 目标会议的编号。
        item_id: 所操作的业务记录编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。
    """
    service.delete_topic(conference_id, user['id'], item_id, expected_etag)


# ---------------------------------------------------------------------------
# 主题报告（管理端）
# ---------------------------------------------------------------------------

@router.get(
    '/manage/conferences/{conference_id}/talks',
    response_model=list[Talk],
)
def list_talks(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> list[Talk]:
    """会议管理员查看本会议的主题报告及报告人。

    Args:
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        符合业务查询条件的记录列表，无匹配时返回空列表。
    """
    return service.talks(conference_id, user['id'])


@router.get(
    '/manage/conferences/{conference_id}/talks/{item_id}',
    response_model=Talk,
)
def get_talk(
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> Talk:
    """会议管理员查看主题报告详情及当前编辑版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        item_id: 所操作的业务记录编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        主题报告详情，并在响应头附上当前编辑版本。

    Raises:
        BusinessError: 报告不存在。
    """
    item = next(
        (item for item in service.talks(conference_id, user['id']) if item.id == str(item_id)),
        None,
    )
    if item is None:
        raise BusinessError('NOT_FOUND', '报告不存在', 404)

    response.headers['ETag'] = item.etag
    return item


@router.post(
    '/manage/conferences/{conference_id}/talks',
    response_model=Talk,
    status_code=201,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def create_talk(
    data: TalkForm,
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> Talk:
    """会议管理员新增主题报告并关联专题和报告嘉宾。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        主题报告及其关联专题、主讲嘉宾、讲稿和展示状态。
    """
    item = service.save_talk(conference_id, user['id'], data)
    response.headers['ETag'] = item.etag
    return item


@router.put(
    '/manage/conferences/{conference_id}/talks/{item_id}',
    response_model=Talk,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def update_talk(
    data: TalkForm,
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> Talk:
    """会议管理员修改指定报告的专题、嘉宾或讲稿。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        item_id: 所操作的业务记录编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        主题报告及其关联专题、主讲嘉宾、讲稿和展示状态。
    """
    item = service.save_talk(
        conference_id,
        user['id'],
        data,
        item_id,
        expected_etag,
    )
    response.headers['ETag'] = item.etag
    return item


@router.delete(
    '/manage/conferences/{conference_id}/talks/{item_id}',
    status_code=204,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def delete_talk(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> None:
    """会议管理员删除尚未安排到日程中的主题报告。

    Args:
        conference_id: 目标会议的编号。
        item_id: 所操作的业务记录编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。
    """
    service.delete_talk(conference_id, user['id'], item_id, expected_etag)


# ---------------------------------------------------------------------------
# 专题与报告公开展示
# ---------------------------------------------------------------------------

@router.get(
    '/conferences/{conference_id}/topics',
    response_model=list[PublicTopic],
)
def public_topics(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    service: ProgramService = Depends(get_service),
) -> list[PublicTopic]:
    """访客查看指定公开会议当前对外展示的专题。

    Args:
        conference_id: 目标会议的编号。
        service: 路由使用的业务服务。

    Returns:
        符合业务查询条件的记录列表，无匹配时返回空列表。
    """
    return service.public(conference_id)[0]


@router.get(
    '/conferences/{conference_id}/topics/{item_id}',
    response_model=PublicTopic,
)
def public_topics_detail(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    service: ProgramService = Depends(get_service),
) -> PublicTopic:
    """访客查看公开会议里已发布的指定专题详情。

    Args:
        conference_id: 目标会议的编号。
        item_id: 所操作的业务记录编号。
        service: 路由使用的业务服务。

    Returns:
        公开专题的名称、简介和报告数量。

    Raises:
        BusinessError: 内容不存在或未公开。
    """
    item = next(
        (item for item in service.public(conference_id)[0] if item.id == str(item_id)),
        None,
    )
    if item is None:
        raise BusinessError('NOT_FOUND', '内容不存在或未公开', 404)

    return item


@router.get(
    '/conferences/{conference_id}/talks',
    response_model=list[PublicTalk],
)
def public_talks(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    service: ProgramService = Depends(get_service),
) -> list[PublicTalk]:
    """访客查看指定公开会议当前对外展示的主题报告。

    Args:
        conference_id: 目标会议的编号。
        service: 路由使用的业务服务。

    Returns:
        符合业务查询条件的记录列表，无匹配时返回空列表。
    """
    return service.public(conference_id)[1]


@router.get(
    '/conferences/{conference_id}/talks/{item_id}',
    response_model=PublicTalk,
)
def public_talks_detail(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    item_id: int = Path(ge=1, le=MAX_BIGINT),
    service: ProgramService = Depends(get_service),
) -> PublicTalk:
    """访客查看公开会议里已发布的主题报告详情。

    Args:
        conference_id: 目标会议的编号。
        item_id: 所操作的业务记录编号。
        service: 路由使用的业务服务。

    Returns:
        公开报告的标题、简介、嘉宾和可公开的讲稿信息。

    Raises:
        BusinessError: 内容不存在或未公开。
    """
    item = next(
        (item for item in service.public(conference_id)[1] if item.id == str(item_id)),
        None,
    )
    if item is None:
        raise BusinessError('NOT_FOUND', '内容不存在或未公开', 404)

    return item
