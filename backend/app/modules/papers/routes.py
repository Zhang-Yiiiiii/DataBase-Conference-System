"""提供论文投稿的 HTTP 接口。"""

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
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api', tags=['论文投稿'])


@router.get('/manage/conferences/{conference_id}/papers', response_model=ManagedPaperPage)
def list_managed_papers(
    request: Request, response: Response, conference_id: int = Path(ge=1, le=MAX_BIGINT),
    keyword: str = Query(default='', max_length=500), status: PaperStatus | None = Query(default=None),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=10, ge=1, le=100),
    user: SessionUser = Depends(get_current_user),
) -> ManagedPaperPage:
    """会议管理员按编号、标题和状态查询会议论文。

    Args:
        request: 当前 HTTP 请求。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        keyword: 用于筛选业务记录的搜索词。
        status: 记录所处的业务状态。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        user: 当前认证用户或用于本次操作的用户资料。

    Returns:
        当前页记录、匹配总数和分页信息。
    """
    response.headers['Cache-Control'] = 'no-store'
    return ManagedPaperService(request.app.state.paper_service).search(conference_id, user['id'], keyword, status, page, page_size)


@router.get('/manage/conferences/{conference_id}/papers/{paper_id}', response_model=PaperDetail)
def get_managed_paper(
    request: Request, response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
) -> PaperDetail:
    """会议管理员查看指定论文的原稿详情和作者资料。

    Args:
        request: 当前 HTTP 请求。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        paper_id: 目标论文的编号。
        user: 当前认证用户或用于本次操作的用户资料。

    Returns:
        原稿基本资料、双语摘要、署名、附件和当前可执行的操作。
    """
    response.headers['Cache-Control'] = 'no-store'
    return ManagedPaperService(request.app.state.paper_service).detail(conference_id, paper_id, user['id'])


def get_paper_service(request: Request) -> PaperService:
    """获取供作者投稿和管理员查询使用的论文服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.paper_service


def get_lifecycle_service(request: Request) -> PaperLifecycleService:
    """取得处理删除、撤稿和截止检查的服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.paper_lifecycle_service


@router.post('/conferences/{conference_id}/paper-files', status_code=201, response_model=FileUploaded,
             dependencies=[Depends(require_upload_origin), Depends(require_csrf)])
def upload_paper_file(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    purpose: PaperFilePurpose = Query(), paper_id: int | None = Query(default=None, ge=1, le=MAX_BIGINT),
    file: UploadFile = File(), user: SessionUser = Depends(get_current_user), service: PaperService = Depends(get_paper_service),
) -> FileUploaded:
    """投稿作者上传新稿或已有论文的正文及补充材料。

    Args:
        conference_id: 目标会议的编号。
        purpose: 上传文件的用途，文件格式和大小限制随用途变化。
        paper_id: 目标论文的编号。
        file: 用户上传的原始文件。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        已上传文件的编号、原始文件名、实际格式及大小。
    """
    return service.upload_file(conference_id, user['id'], purpose, file.filename, file.file, paper_id)


async def check_registration_size(request: Request) -> None:
    """登记表单最多 2 MB；作者人数不另设业务上限。

    Args:
        request: 当前 HTTP 请求。

    Raises:
        BusinessError: 投稿表单不能超过2MB。
    """
    if len(await request.body()) > 2 * 1024 * 1024:
        raise BusinessError('PAPER_FORM_TOO_LARGE', '投稿表单不能超过2MB', 413)


@router.post('/conferences/{conference_id}/papers', status_code=201, response_model=PaperDetail,
             dependencies=[Depends(require_json_origin), Depends(require_csrf), Depends(check_registration_size)])
def register_paper(
    data: PaperCreate, response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user), service: PaperService = Depends(get_paper_service),
) -> PaperDetail:
    """投稿作者登记新论文并查看保存成功的原稿详情。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        供界面展示的业务详情和当前可执行的操作。
    """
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
    """论文提交人分页查看本人已经登记的全部投稿。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。
        lifecycle: 推进投稿送审资格判定的业务服务。

    Returns:
        当前页投稿论文及符合查询范围的总数。
    """
    response.headers['Cache-Control'] = 'no-store'
    lifecycle.check_due(user['id'])
    return service.list_owned(user['id'], page, page_size)


@router.get('/papers/{paper_id}', response_model=PaperDetail)
def get_my_paper(
    response: Response, paper_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user), service: PaperService = Depends(get_paper_service),
    lifecycle: PaperLifecycleService = Depends(get_lifecycle_service),
) -> PaperDetail:
    """论文提交人查看本人原稿及后续使用的编辑版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        paper_id: 目标论文的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。
        lifecycle: 推进投稿送审资格判定的业务服务。

    Returns:
        原稿基本资料、双语摘要、署名、附件和当前可执行的操作。
    """
    lifecycle.check_due(user['id'])
    detail = service.get_owned(paper_id, user['id'])
    response.headers['Cache-Control'] = 'no-store'
    response.headers['ETag'] = f'"{detail.updated_at.isoformat()}"'
    return detail


@router.delete('/papers/{paper_id}', status_code=204,
               dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def delete_my_paper(
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user), lifecycle: PaperLifecycleService = Depends(get_lifecycle_service),
) -> Response:
    """论文提交人在摘要截止前删除符合条件的本人投稿。

    Args:
        paper_id: 目标论文的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        lifecycle: 推进投稿送审资格判定的业务服务。

    Returns:
        成功删除本人稿件后的无正文响应。
    """
    lifecycle.close(paper_id, user['id'], expected_etag)
    return Response(status_code=204)


@router.post('/papers/{paper_id}/withdrawal', response_model=PaperDetail,
             dependencies=[Depends(require_json_origin), Depends(require_csrf)])
def withdraw_my_paper(
    data: PaperWithdrawal, response: Response,
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user), lifecycle: PaperLifecycleService = Depends(get_lifecycle_service),
) -> PaperDetail:
    """填写原因撤稿，保留原稿并返回新的状态与版本。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        paper_id: 目标论文的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        lifecycle: 推进投稿送审资格判定的业务服务。

    Returns:
        供界面展示的业务详情和当前可执行的操作。
    """
    lifecycle.close(paper_id, user['id'], expected_etag, data.reason)
    detail = lifecycle.papers.get_owned(paper_id, user['id'])
    response.headers['Cache-Control'] = 'no-store'
    response.headers['ETag'] = f'"{detail.updated_at.isoformat()}"'
    return detail


@router.put('/papers/{paper_id}', response_model=PaperDetail,
            dependencies=[Depends(require_json_origin), Depends(require_csrf), Depends(check_registration_size)])
def update_my_paper(
    data: PaperUpdate, response: Response,
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user), service: PaperService = Depends(get_paper_service),
) -> PaperDetail:
    """投稿作者按当前编辑版本保存本人论文的原稿。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        paper_id: 目标论文的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        供界面展示的业务详情和当前可执行的操作。
    """
    detail = service.update(paper_id, user['id'], data, expected_etag)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['ETag'] = f'"{detail.updated_at.isoformat()}"'
    return detail
