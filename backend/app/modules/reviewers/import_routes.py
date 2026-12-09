"""定义专家批量导入的 HTTP 接口。"""

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Path, Query, Request, Response, UploadFile

from app.core.errors import BusinessError
from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.files.routes import require_upload_origin
from app.modules.reviewers.import_service import ExpertImportService, MAX_BYTES
from app.modules.reviewers.schemas import ExpertImportRequest, ExpertImportResult
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api/manage/conferences/{conference_id}/experts', tags=['专家批量导入'])


def get_import_service(request: Request) -> ExpertImportService:
    """获取供会议管理员批量导入专家的应用服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.expert_import_service


@router.get('/import-template')
def template(conference_id: int = Path(ge=1, le=MAX_BIGINT), kind: Literal['reviewer', 'guest'] = Query(default='reviewer'),
             user: SessionUser = Depends(get_current_user), service: ExpertImportService = Depends(get_import_service)) -> Response:
    """会议管理员下载审稿人或报告嘉宾的导入模板。

    Args:
        conference_id: 目标会议的编号。
        kind: reviewer 导入审稿人，guest 导入报告嘉宾。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        与所选专家身份对应的 CSV 模板下载响应。
    """
    service.require_admin(conference_id, user['id'])
    return Response(service.template(), media_type='text/csv; charset=utf-8', headers={
        'Content-Disposition': 'attachment; filename="reviewers-template.csv"', 'Cache-Control': 'no-store'})


@router.post('/import-preview', response_model=ExpertImportResult,
             dependencies=[Depends(require_upload_origin), Depends(require_csrf)])
def preview(response: Response, conference_id: int = Path(ge=1, le=MAX_BIGINT),
            file: UploadFile = File(), kind: Literal['reviewer', 'guest'] = Form(default='reviewer'),
            user: SessionUser = Depends(get_current_user), service: ExpertImportService = Depends(get_import_service)) -> ExpertImportResult:
    """会议管理员预检专家名单并查看每行的校验结果。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        file: 用户上传的原始文件。
        kind: reviewer 导入审稿人，guest 导入报告嘉宾。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        逐行处理结果及各类导入结果汇总。

    Raises:
        BusinessError: 请选择CSV文件。
    """
    service.require_admin(conference_id, user['id'])
    if not (file.filename or '').lower().endswith('.csv'):
        raise BusinessError('IMPORT_FILE_INVALID', '请选择CSV文件', 422)
    rows = service.parse(file.file.read(MAX_BYTES + 1))
    response.headers['Cache-Control'] = 'no-store'
    return service.process(conference_id, user['id'], rows, kind=kind)


async def check_import_size(request: Request) -> None:
    """确认表单留出 CSV 转换为 JSON 后的空间，最多 8 MB。

    Args:
        request: 当前 HTTP 请求。

    Raises:
        BusinessError: 导入确认表单不能超过8MB。
    """
    if len(await request.body()) > MAX_BYTES * 4:
        raise BusinessError('IMPORT_SIZE_INVALID', '导入确认表单不能超过8MB', 413)


@router.post('/import', response_model=ExpertImportResult,
             dependencies=[Depends(require_json_origin), Depends(require_csrf), Depends(check_import_size)])
def confirm(data: ExpertImportRequest, response: Response, conference_id: int = Path(ge=1, le=MAX_BIGINT),
            user: SessionUser = Depends(get_current_user), service: ExpertImportService = Depends(get_import_service)) -> ExpertImportResult:
    """会议管理员正式导入专家名单并查看逐行结果。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        专家逐行导入结果，以及新建、关联、跳过和失败的数量。
    """
    response.headers['Cache-Control'] = 'no-store'
    return service.process(conference_id, user['id'], data.rows, confirm=True, kind=data.kind)
