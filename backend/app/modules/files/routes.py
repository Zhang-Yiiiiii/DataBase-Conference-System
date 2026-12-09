"""提供文件管理的 HTTP 接口。"""

from typing import Literal

from fastapi import APIRouter, Depends, File, Path, Request, UploadFile
from fastapi.responses import FileResponse

from app.core.errors import BusinessError
from app.modules.auth.dependencies import COOKIE_NAME, get_auth_service, get_current_user, require_csrf
from app.modules.auth.service import AuthService
from app.modules.auth.types import SessionUser
from app.modules.files.schemas import FileUploaded
from app.modules.files.service import FileService
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix="/api", tags=["文件"])


def get_file_service(request: Request) -> FileService:
    """获取供文件上传和访问接口使用的文件服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.file_service


def require_upload_origin(request: Request) -> None:
    """校验提交文件的请求是否来自受信任的站点。

    Args:
        request: 当前 HTTP 请求。

    Raises:
        BusinessError: 请求来源不允许。
    """
    if request.headers.get('origin') not in request.app.state.settings.allowed_origins:
        raise BusinessError("INVALID_ORIGIN", "请求来源不允许", 403)


def get_optional_user(request: Request, service: AuthService = Depends(get_auth_service)) -> SessionUser | None:
    """读取文件访问请求中的可选登录身份。

    Args:
        request: 当前 HTTP 请求。
        service: 路由使用的业务服务。

    Returns:
        已识别的会话用户。凭证失效或未提供时返回 None。
    """
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        user = service.resolve(token)
    except BusinessError as error:
        if error.status_code == 401:
            return None
        raise
    return None if user['must_change_password'] else user


@router.post('/manage/conferences/{conference_id}/files/logo', response_model=FileUploaded, status_code=201,
             dependencies=[Depends(require_upload_origin), Depends(require_csrf)])
def upload_logo(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    file: UploadFile = File(),
    user: SessionUser = Depends(get_current_user),
    service: FileService = Depends(get_file_service),
) -> FileUploaded:
    """会议管理员上传主办或协办单位的标志图片。

    Args:
        conference_id: 目标会议的编号。
        file: 用户上传的原始文件。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        已上传文件的编号、原始文件名、实际格式及大小。
    """
    return service.upload_logo(conference_id, user['id'], file.filename, file.file)


@router.api_route('/files/{file_id}/content', methods=['GET', 'HEAD'], response_class=FileResponse)
def get_file_content(
    file_id: int = Path(ge=1, le=MAX_BIGINT),
    disposition: Literal['inline', 'attachment'] = 'inline',
    user: SessionUser | None = Depends(get_optional_user),
    service: FileService = Depends(get_file_service),
) -> FileResponse:
    """按访问权限提供公开或私有文件的预览与下载。

    Args:
        file_id: 关联的上传文件编号。
        disposition: 文件的呈现方式，区分预览与下载。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        供界面展示的业务详情和当前可执行的操作。
    """
    record, path = service.get_content(file_id, user['id'] if user else None)
    media_types = {'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'pdf': 'application/pdf',
                   'doc': 'application/msword', 'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                   'zip': 'application/zip', 'ppt': 'application/vnd.ms-powerpoint',
                   'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation'}
    # Word、PowerPoint和ZIP统一下载，PDF及图片允许浏览器预览
    display = disposition if record.file_type in {'pdf', 'png', 'jpg', 'jpeg'} else 'attachment'
    return FileResponse(path, media_type=media_types[record.file_type],
                        filename=record.original_name, content_disposition_type=display,
                        headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


@router.post('/me/files/photo', response_model=FileUploaded, status_code=201,
             dependencies=[Depends(require_upload_origin), Depends(require_csrf)])
def upload_photo(
    file: UploadFile = File(),
    user: SessionUser = Depends(get_current_user),
    service: FileService = Depends(get_file_service),
) -> FileUploaded:
    """用户上传可关联到本人资料页面的个人照片。

    Args:
        file: 用户上传的原始文件。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        已上传文件的编号、原始文件名、实际格式及大小。
    """
    return service.upload_image(user['id'], file.filename, file.file)
