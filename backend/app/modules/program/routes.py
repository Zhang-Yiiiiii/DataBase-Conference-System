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

router = APIRouter(prefix='/api', tags=['专题与主题报告'])


def get_service(request: Request, response: Response) -> ProgramService:
    """取得主题报告服务，读写内容不使用缓存。"""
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
    """本人嘉宾会议，提供加入审稿身份入口。"""
    return service.own_guests(user['id'])


@router.post(
    '/conferences/{conference_id}/me/reviewer',
    response_model=ReviewerProfile,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def join_reviewer(
    data: ReviewerProfileUpdate,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> ReviewerProfile:
    """嘉宾本人填写容量和领域后加入审稿身份。"""
    return service.join_reviewer(conference_id, user['id'], data)


@router.get(
    '/manage/conferences/{conference_id}/guests',
    response_model=GuestPage,
)
def guests(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    q: str = Query(default='', max_length=200),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> GuestPage:
    """管理员检索本会议嘉宾。"""
    return service.guests(conference_id, user['id'], page, page_size, q)


@router.get(
    '/manage/conferences/{conference_id}/guests/{guest_id}',
    response_model=Guest,
)
def guest_detail(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    guest_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> Guest:
    """管理端读取嘉宾联系方式及报告关联数量。"""
    return service.guest_detail(conference_id, user['id'], guest_id)


@router.post(
    '/manage/conferences/{conference_id}/guests',
    response_model=GuestAdded,
    status_code=201,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def add_guest(
    data: GuestCreate,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> GuestAdded:
    """复用专家基本资料表单增加嘉宾；新邮箱创建账号并入队初始密码邮件。"""
    return service.add_guest(conference_id, user['id'], data)


@router.delete(
    '/manage/conferences/{conference_id}/guests/{guest_id}',
    status_code=204,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def delete_guest(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    guest_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> None:
    """移除无报告引用的嘉宾身份。"""
    service.delete_guest(conference_id, user['id'], guest_id)


@router.post(
    '/manage/conferences/{conference_id}/files/slides',
    response_model=FileUploaded,
    status_code=201,
    dependencies=[Depends(require_upload_origin), Depends(require_csrf)],
)
def upload_slides(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    file: UploadFile = File(),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> FileUploaded:
    """上传报告讲稿，支持10MB以内PPT、PPTX、PDF。"""
    return service.upload(conference_id, user['id'], file.filename, file.file)


# ---------------------------------------------------------------------------
# 会议专题（管理端）
# ---------------------------------------------------------------------------

@router.get(
    '/manage/conferences/{conference_id}/topics',
    response_model=list[Topic],
)
def list_topics(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> list[Topic]:
    """读取本会议专题。"""
    return service.topics(conference_id, user['id'])


@router.get(
    '/manage/conferences/{conference_id}/topics/{item_id}',
    response_model=Topic,
)
def get_topic(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    item_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> Topic:
    """读取专题详情及编辑版本。"""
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
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> Topic:
    """新增专题，关联与权限校验在服务层完成。"""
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
    conference_id: int = Path(ge=1, le=9223372036854775807),
    item_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> Topic:
    """按读取时的版本修改专题。"""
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
    conference_id: int = Path(ge=1, le=9223372036854775807),
    item_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> None:
    """移除无业务引用的专题。"""
    service.delete_topic(conference_id, user['id'], item_id, expected_etag)


# ---------------------------------------------------------------------------
# 主题报告（管理端）
# ---------------------------------------------------------------------------

@router.get(
    '/manage/conferences/{conference_id}/talks',
    response_model=list[Talk],
)
def list_talks(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> list[Talk]:
    """读取本会议报告。"""
    return service.talks(conference_id, user['id'])


@router.get(
    '/manage/conferences/{conference_id}/talks/{item_id}',
    response_model=Talk,
)
def get_talk(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    item_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> Talk:
    """读取报告详情及编辑版本。"""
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
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> Talk:
    """新增报告，关联与权限校验在服务层完成。"""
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
    conference_id: int = Path(ge=1, le=9223372036854775807),
    item_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> Talk:
    """按读取时的版本修改报告。"""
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
    conference_id: int = Path(ge=1, le=9223372036854775807),
    item_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ProgramService = Depends(get_service),
) -> None:
    """移除无业务引用的报告。"""
    service.delete_talk(conference_id, user['id'], item_id, expected_etag)


# ---------------------------------------------------------------------------
# 专题与报告公开展示
# ---------------------------------------------------------------------------

@router.get(
    '/conferences/{conference_id}/topics',
    response_model=list[PublicTopic],
)
def public_topics(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    service: ProgramService = Depends(get_service),
) -> list[PublicTopic]:
    """读取满足公开依赖的展示内容。"""
    return service.public(conference_id)[0]


@router.get(
    '/conferences/{conference_id}/topics/{item_id}',
    response_model=PublicTopic,
)
def public_topics_detail(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    item_id: int = Path(ge=1, le=9223372036854775807),
    service: ProgramService = Depends(get_service),
) -> PublicTopic:
    """公开单项详情，下架内容返回不存在。"""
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
    conference_id: int = Path(ge=1, le=9223372036854775807),
    service: ProgramService = Depends(get_service),
) -> list[PublicTalk]:
    """读取满足公开依赖的展示内容。"""
    return service.public(conference_id)[1]


@router.get(
    '/conferences/{conference_id}/talks/{item_id}',
    response_model=PublicTalk,
)
def public_talks_detail(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    item_id: int = Path(ge=1, le=9223372036854775807),
    service: ProgramService = Depends(get_service),
) -> PublicTalk:
    """公开单项详情，下架内容返回不存在。"""
    item = next(
        (item for item in service.public(conference_id)[1] if item.id == str(item_id)),
        None,
    )
    if item is None:
        raise BusinessError('NOT_FOUND', '内容不存在或未公开', 404)

    return item
