from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Path, Query, Request, Response, UploadFile

from app.core.errors import BusinessError
from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.files.routes import require_upload_origin
from app.modules.reviewers.import_service import ExpertImportService, MAX_BYTES
from app.modules.reviewers.schemas import ExpertImportRequest, ExpertImportResult

router = APIRouter(prefix='/api/manage/conferences/{conference_id}/experts', tags=['专家批量导入'])


def get_import_service(request: Request) -> ExpertImportService:
    """取得应用共用的导入服务。"""
    return request.app.state.expert_import_service


@router.get('/import-template')
def template(conference_id: int = Path(ge=1, le=9223372036854775807), kind: Literal['reviewer','guest'] = Query(default='reviewer'),
             user: SessionUser = Depends(get_current_user), service: ExpertImportService = Depends(get_import_service)) -> Response:
    """提供本会议管理员可下载的UTF-8 BOM模板，支持审稿人与嘉宾导入。"""
    service.require_admin(conference_id, user['id'])
    return Response(service.template(), media_type='text/csv; charset=utf-8', headers={
        'Content-Disposition': 'attachment; filename="reviewers-template.csv"', 'Cache-Control': 'no-store'})


@router.post('/import-preview', response_model=ExpertImportResult,
             dependencies=[Depends(require_upload_origin), Depends(require_csrf)])
def preview(response: Response, conference_id: int = Path(ge=1, le=9223372036854775807),
            file: UploadFile = File(), kind: Literal['reviewer','guest'] = Form(default='reviewer'),
            user: SessionUser = Depends(get_current_user), service: ExpertImportService = Depends(get_import_service)) -> ExpertImportResult:
    """先验证管理权限，再限量读取CSV并返回逐行预检结果。"""
    service.require_admin(conference_id, user['id'])
    if not (file.filename or '').lower().endswith('.csv'):
        raise BusinessError('IMPORT_FILE_INVALID', '请选择CSV文件', 422)
    rows = service.parse(file.file.read(MAX_BYTES + 1))
    response.headers['Cache-Control'] = 'no-store'
    return service.process(conference_id, user['id'], rows, kind=kind)


async def check_import_size(request: Request) -> None:
    """确认表单留出CSV转换为JSON后的空间，最多8MB。"""
    if len(await request.body()) > MAX_BYTES * 4:
        raise BusinessError('IMPORT_SIZE_INVALID', '导入确认表单不能超过8MB', 413)


@router.post('/import', response_model=ExpertImportResult,
             dependencies=[Depends(require_json_origin), Depends(require_csrf), Depends(check_import_size)])
def confirm(data: ExpertImportRequest, response: Response, conference_id: int = Path(ge=1, le=9223372036854775807),
            user: SessionUser = Depends(get_current_user), service: ExpertImportService = Depends(get_import_service)) -> ExpertImportResult:
    """重新校验确认的记录，每行单独事务，返回实际保存结果及失败原因。"""
    response.headers['Cache-Control'] = 'no-store'
    return service.process(conference_id, user['id'], data.rows, confirm=True, kind=data.kind)
