from typing import Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import FileResponse

from app.modules.auth.dependencies import get_current_user
from app.modules.auth.types import SessionUser
from app.modules.reviews.schemas import ReviewPaper, ReviewTaskPage
from app.modules.reviews.service import ReviewTaskService

router = APIRouter(prefix='/api', tags=['评审工作台'])


def get_review_service(request: Request) -> ReviewTaskService:
    """取得应用组装的评审任务服务。"""
    return request.app.state.review_task_service


@router.get('/me/review-tasks', response_model=ReviewTaskPage)
def list_tasks(
    response: Response,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user: SessionUser = Depends(get_current_user),
    service: ReviewTaskService = Depends(get_review_service),
) -> ReviewTaskPage:
    """读取会话用户的评审任务，分页参数由查询字符串提供。"""
    response.headers['Cache-Control'] = 'no-store'  # 私有任务列表禁止浏览器缓存
    return service.list_tasks(user['id'], page, page_size)


@router.get('/review-tasks/{task_id}/paper', response_model=ReviewPaper)
def get_paper(
    response: Response,
    task_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: ReviewTaskService = Depends(get_review_service),
) -> ReviewPaper:
    """返回任务对应的匿名论文资料，不返回作者和其他审稿人的信息。"""
    response.headers['Cache-Control'] = 'no-store'
    return service.paper(user['id'], task_id)


@router.api_route(
    '/review-tasks/{task_id}/files/{file_id}/content',
    methods=['GET', 'HEAD'],
    response_class=FileResponse,
)
def get_file(
    task_id: int = Path(ge=1, le=9223372036854775807),
    file_id: int = Path(ge=1, le=9223372036854775807),
    disposition: Literal['inline', 'attachment'] = 'inline',
    user: SessionUser = Depends(get_current_user),
    service: ReviewTaskService = Depends(get_review_service),
) -> FileResponse:
    """按任务权限提供预览、下载及区间读取，响应使用匿名文件名。"""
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
