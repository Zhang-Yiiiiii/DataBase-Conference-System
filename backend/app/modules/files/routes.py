from typing import Literal

from fastapi import APIRouter, Depends, File, Path, Request, UploadFile
from fastapi.responses import FileResponse

from app.core.errors import BusinessError
from app.modules.auth.dependencies import COOKIE_NAME, get_auth_service, get_current_user, require_csrf
from app.modules.auth.service import AuthService
from app.modules.auth.types import SessionUser
from app.modules.files.schemas import FileUploaded
from app.modules.files.service import FileService

router = APIRouter(prefix="/api", tags=["文件"])


def get_file_service(request: Request) -> FileService:
    """取得当前应用的文件服务。"""
    return request.app.state.file_service


def require_upload_origin(request: Request) -> None:
    """检查上传请求来源，multipart类型由文件参数解析处理。"""
    if request.headers.get('origin') not in request.app.state.settings.allowed_origins:
        raise BusinessError("INVALID_ORIGIN", "请求来源不允许", 403)


def get_optional_user(request: Request, service: AuthService = Depends(get_auth_service)) -> SessionUser | None:
    """文件读取允许访客；有效会话用于私有权限，过期Cookie不阻止公开图片读取。"""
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
    conference_id: int = Path(ge=1, le=9223372036854775807),
    file: UploadFile = File(),
    user: SessionUser = Depends(get_current_user),
    service: FileService = Depends(get_file_service),
) -> FileUploaded:
    """接收multipart图片，conference_id限定会议权限，file为上传内容，user来自会话。"""
    return service.upload_logo(conference_id, user['id'], file.filename, file.file)


@router.api_route('/files/{file_id}/content', methods=['GET', 'HEAD'], response_class=FileResponse)
def get_file_content(
    file_id: int = Path(ge=1, le=9223372036854775807),
    disposition: Literal['inline', 'attachment'] = 'inline',
    user: SessionUser | None = Depends(get_optional_user),
    service: FileService = Depends(get_file_service),
) -> FileResponse:
    """权限检查后返回文件，GET、HEAD与Range读取共用检查。

    file_id来自路径；disposition控制预览或下载；user为空表示访客。
    FileResponse处理文件流和区间请求，磁盘目录不对外开放。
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
    """上传个人照片，用户编号取自会话，返回文件编号供保存个人资料时关联。"""
    return service.upload_image(user['id'], file.filename, file.file)
