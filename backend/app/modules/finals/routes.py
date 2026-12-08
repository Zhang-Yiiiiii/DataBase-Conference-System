from fastapi import APIRouter, Depends, File, Path, Query, Request, UploadFile

from app.modules.auth.dependencies import (
    get_current_user,
    require_csrf,
    require_json_origin,
)
from app.modules.auth.types import SessionUser
from app.modules.files.documents import PaperFilePurpose
from app.modules.files.routes import require_upload_origin
from app.modules.files.schemas import FileUploaded
from app.modules.finals.schemas import (
    FinalCheck,
    FinalCheckInput,
    FinalResponse,
    FinalSubmit,
)
from app.modules.finals.service import FinalService

router = APIRouter(prefix='/api', tags=['定稿与检查'])


def get_service(request: Request) -> FinalService:
    """取得定稿服务。"""
    return request.app.state.final_service


@router.get('/papers/{paper_id}/final', response_model=FinalResponse)
def read(
    paper_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: FinalService = Depends(get_service),
) -> FinalResponse:
    """提交人查看当前定稿与锁定署名。"""
    return service.read(paper_id, user['id'])


@router.put(
    '/papers/{paper_id}/final',
    response_model=FinalResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def submit(
    data: FinalSubmit,
    paper_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: FinalService = Depends(get_service),
) -> FinalResponse:
    """正式提交定稿，成功后锁定内容等待检查。"""
    return service.submit(paper_id, user['id'], data)


@router.post(
    '/papers/{paper_id}/final/files',
    response_model=FileUploaded,
    status_code=201,
    dependencies=[Depends(require_upload_origin), Depends(require_csrf)],
)
def upload(
    paper_id: int = Path(ge=1, le=9223372036854775807),
    purpose: PaperFilePurpose = Query(),
    file: UploadFile = File(),
    user: SessionUser = Depends(get_current_user),
    service: FinalService = Depends(get_service),
) -> FileUploaded:
    """定稿开放填写时上传文件；上传成功后还需正式提交。"""
    return service.upload(paper_id, user['id'], purpose, file.filename, file.file)


@router.get(
    '/manage/conferences/{conference_id}/papers/{paper_id}/final',
    response_model=FinalResponse,
)
def managed(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    paper_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: FinalService = Depends(get_service),
) -> FinalResponse:
    """本会议管理员读取当前定稿和检查历史。"""
    return service.read(paper_id, user['id'], conference_id)


@router.post(
    '/manage/conferences/{conference_id}/papers/{paper_id}/final/checks',
    response_model=FinalResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def check(
    data: FinalCheckInput,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    paper_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: FinalService = Depends(get_service),
) -> FinalResponse:
    """检查当前待检查轮次，退回时保存原因和修改期限。"""
    return service.check(conference_id, paper_id, user['id'], data)


@router.get('/papers/{paper_id}/final/checks', response_model=list[FinalCheck])
def history(
    paper_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: FinalService = Depends(get_service),
) -> list[FinalCheck]:
    """提交人查看各轮检查结论。"""
    return service.read(paper_id, user['id']).checks


@router.get(
    '/manage/conferences/{conference_id}/papers/{paper_id}/final/checks',
    response_model=list[FinalCheck],
)
def managed_history(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    paper_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: FinalService = Depends(get_service),
) -> list[FinalCheck]:
    """本会议管理员查看各轮检查结论。"""
    return service.read(paper_id, user['id'], conference_id).checks
