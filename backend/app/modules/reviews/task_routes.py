"""提供论文评审的 HTTP 接口。"""

from typing import Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import FileResponse

from app.modules.auth.dependencies import get_current_user
from app.modules.auth.types import SessionUser
from app.modules.reviews.task_schemas import ReviewPaper, ReviewTaskPage
from app.modules.reviews.task_service import ReviewTaskService
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api', tags=['评审工作台'])


def get_review_service(request: Request) -> ReviewTaskService:
    """获取供审稿人查看任务及匿名稿件的应用服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.review_task_service


@router.get('/me/review-tasks', response_model=ReviewTaskPage)
def list_tasks(
    response: Response,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: SessionUser = Depends(get_current_user),
    service: ReviewTaskService = Depends(get_review_service),
) -> ReviewTaskPage:
    """当前审稿人分页查看自己可以访问的评审任务。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        page: 从 1 开始的页码。
        page_size: 每页最多返回的记录数。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前页可查看的审稿任务及匹配总数。
    """
    response.headers['Cache-Control'] = 'no-store'  # 私有任务列表禁止浏览器缓存
    return service.list_tasks(user['id'], page, page_size)


@router.get('/review-tasks/{task_id}/paper', response_model=ReviewPaper)
def get_paper(
    response: Response,
    task_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ReviewTaskService = Depends(get_review_service),
) -> ReviewPaper:
    """返回任务对应的匿名论文资料，不返回作者和其他审稿人的信息。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        task_id: 目标审稿任务的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        审稿人可见的匿名论文信息、正文及补充文件。
    """
    response.headers['Cache-Control'] = 'no-store'
    return service.paper(user['id'], task_id)


@router.api_route(
    '/review-tasks/{task_id}/files/{file_id}/content',
    methods=['GET', 'HEAD'],
    response_class=FileResponse,
)
def get_file(
    task_id: int = Path(ge=1, le=MAX_BIGINT),
    file_id: int = Path(ge=1, le=MAX_BIGINT),
    disposition: Literal['inline', 'attachment'] = 'inline',
    user: SessionUser = Depends(get_current_user),
    service: ReviewTaskService = Depends(get_review_service),
) -> FileResponse:
    """按任务权限提供预览、下载及区间读取，响应使用匿名文件名。

    Args:
        task_id: 目标审稿任务的编号。
        file_id: 关联的上传文件编号。
        disposition: 文件的呈现方式，区分预览与下载。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        供界面展示的业务详情和当前可执行的操作。
    """
    record, path = service.file(user['id'], task_id, file_id)

    # 映射允许的文件扩展名到对应 MIME 类型
    media = {
        'pdf': 'application/pdf',
        'png': 'image/png',
        'jpg': 'image/jpeg',
        'jpeg': 'image/jpeg',
        'doc': 'application/msword',
        'docx': (
            'application/vnd.openxmlformats-officedocument'
            '.wordprocessingml.document'
        ),
        'zip': 'application/zip',
    }

    # 仅 PDF 与图片支持内联预览，其余格式强制作为附件下载
    display = (
        disposition
        if record.file_type in {'pdf', 'png', 'jpg', 'jpeg'}
        else 'attachment'
    )

    return FileResponse(
        path,
        media_type=media.get(record.file_type, 'application/octet-stream'),
        filename=record.name,
        content_disposition_type=display,
        headers={
            'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff',
        },
    )
