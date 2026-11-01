from fastapi import APIRouter, Depends, Path, Query, Request, Response, Header, File, UploadFile

from app.core.errors import BusinessError
from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.papers.schemas import PaperCreate, PaperDetail, PaperList, PaperUpdate
from app.modules.papers.service import PaperService
from app.modules.files.routes import require_upload_origin
from app.modules.files.documents import PaperFilePurpose
from app.modules.files.schemas import FileUploaded
from app.modules.papers.schemas import PaperWithdrawal
from app.modules.papers.lifecycle import PaperLifecycleService
from app.modules.papers.managed import ManagedPaperService, ManagedPaperPage, PaperStatus

router = APIRouter(prefix='/api', tags=['论文投稿'])


@router.get('/manage/conferences/{conference_id}/papers', response_model=ManagedPaperPage)
def list_managed_papers(
    request: Request, response: Response, conference_id: int = Path(ge=1, le=9223372036854775807),
    keyword: str = Query(default='', max_length=500), status: PaperStatus | None = Query(default=None),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=10, ge=1, le=100),
    user: SessionUser = Depends(get_current_user),
) -> ManagedPaperPage:
    """管理员按编号、标题和状态分页查询，管理权限由服务按会议检查。"""
    response.headers['Cache-Control'] = 'no-store'
    return ManagedPaperService(request.app.state.paper_service).search(conference_id, user['id'], keyword, status, page, page_size)


@router.get('/manage/conferences/{conference_id}/papers/{paper_id}', response_model=PaperDetail)
def get_managed_paper(
    request: Request, response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    paper_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
) -> PaperDetail:
    """管理员查看原稿详情；论文编号必须属于路径中的会议。"""
    response.headers['Cache-Control'] = 'no-store'
    return ManagedPaperService(request.app.state.paper_service).detail(conference_id, paper_id, user['id'])


def get_paper_service(request: Request) -> PaperService:
    """取得当前应用的论文服务。"""
    return request.app.state.paper_service


def get_lifecycle_service(request: Request) -> PaperLifecycleService:
    """取得处理删除、撤稿和截止检查的服务。"""
    return request.app.state.paper_lifecycle_service


@router.post('/conferences/{conference_id}/paper-files', status_code=201, response_model=FileUploaded,
             dependencies=[Depends(require_upload_origin), Depends(require_csrf)])
def upload_paper_file(
    conference_id: int = Path(ge=1, le=9223372036854775807),
    purpose: PaperFilePurpose = Query(), paper_id: int | None = Query(default=None, ge=1, le=9223372036854775807),
    file: UploadFile = File(), user: SessionUser = Depends(get_current_user), service: PaperService = Depends(get_paper_service),
) -> FileUploaded:
    """按用途上传正文或补充文件；已有论文提供paper_id以使用正文截止窗口。"""
    return service.upload_file(conference_id, user['id'], purpose, file.filename, file.file, paper_id)


async def check_registration_size(request: Request) -> None:
    """登记表单最多2MB；作者人数不另设业务上限。"""
    if len(await request.body()) > 2 * 1024 * 1024:
        raise BusinessError('PAPER_FORM_TOO_LARGE', '投稿表单不能超过2MB', 413)


@router.post('/conferences/{conference_id}/papers', status_code=201, response_model=PaperDetail,
             dependencies=[Depends(require_json_origin), Depends(require_csrf), Depends(check_registration_size)])
def register_paper(
    data: PaperCreate, response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user), service: PaperService = Depends(get_paper_service),
) -> PaperDetail:
    """登记论文并返回已保存的详情；提交人来自会话，会议编号来自路径。"""
    result = service.register(conference_id, user['id'], data)
    detail = service.get_owned(int(result.id), user['id'])
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Location'] = f'/api/papers/{result.id}'
    response.headers['ETag'] = f'"{detail.updated_at.isoformat()}"'
    return detail


@router.get('/me/papers', response_model=PaperList)
def list_my_papers(
    response: Response, page: int = Query(default=1, ge=1), page_size: int = Query(default=10, ge=1, le=100),
    user: SessionUser = Depends(get_current_user), service: PaperService = Depends(get_paper_service),
    lifecycle: PaperLifecycleService = Depends(get_lifecycle_service),
) -> PaperList:
    """返回本人提交的论文列表，页码及每页条数来自查询参数。"""
    response.headers['Cache-Control'] = 'no-store'
    lifecycle.check_due(user['id'])
    return service.list_owned(user['id'], page, page_size)


@router.get('/papers/{paper_id}', response_model=PaperDetail)
def get_my_paper(
    response: Response, paper_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user), service: PaperService = Depends(get_paper_service),
    lifecycle: PaperLifecycleService = Depends(get_lifecycle_service),
) -> PaperDetail:
    """只允许提交人读取原稿详情，同时返回后续编辑使用的版本。"""
    lifecycle.check_due(user['id'])
    detail = service.get_owned(paper_id, user['id'])
    response.headers['Cache-Control'] = 'no-store'
    response.headers['ETag'] = f'"{detail.updated_at.isoformat()}"'
    return detail


@router.delete('/papers/{paper_id}', status_code=204,
               dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def delete_my_paper(
    paper_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user), lifecycle: PaperLifecycleService = Depends(get_lifecycle_service),
) -> Response:
    """按页面版本删除本人论文，摘要截止前允许；编号保留。"""
    lifecycle.close(paper_id, user['id'], expected_etag)
    return Response(status_code=204)


@router.post('/papers/{paper_id}/withdrawal', response_model=PaperDetail,
             dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def withdraw_my_paper(
    data: PaperWithdrawal, response: Response,
    paper_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user), lifecycle: PaperLifecycleService = Depends(get_lifecycle_service),
) -> PaperDetail:
    """填写原因撤稿，保留原稿并返回新的状态与版本。"""
    lifecycle.close(paper_id, user['id'], expected_etag, data.reason)
    detail = lifecycle.papers.get_owned(paper_id, user['id'])
    response.headers['Cache-Control'] = 'no-store'
    response.headers['ETag'] = f'"{detail.updated_at.isoformat()}"'
    return detail


@router.put('/papers/{paper_id}', response_model=PaperDetail,
            dependencies=[Depends(require_json_origin), Depends(require_csrf), Depends(check_registration_size)])
def update_my_paper(
    data: PaperUpdate, response: Response,
    paper_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user), service: PaperService = Depends(get_paper_service),
) -> PaperDetail:
    """保存完整原稿表单，If-Match携带旧版本，返回新详情与版本。"""
    detail = service.update(paper_id, user['id'], data, expected_etag)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['ETag'] = f'"{detail.updated_at.isoformat()}"'
    return detail
