"""定义论文复评的 HTTP 接口。"""

from fastapi import APIRouter, Depends, Header, Path, Request, Response

from app.modules.auth.dependencies import (
    get_current_user,
    require_csrf,
    require_json_origin,
)
from app.modules.auth.types import SessionUser
from app.modules.reviews.reassessment import (
    ReassessmentForm,
    ReassessmentResponse,
    ReassessmentService,
)
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api/review-tasks/{task_id}/reassessment', tags=['复评'])


def get_service(request: Request) -> ReassessmentService:
    """获取供审稿人查看和提交复评建议的应用服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.reassessment_service


def respond(
    response: Response,
    result: tuple[ReassessmentResponse, str],
) -> ReassessmentResponse:
    """返回审稿人复评内容、有效期限及最新编辑版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        result: 本次提交、校验或检查所得的业务结果。

    Returns:
        当前复评建议、有效期限及审稿人可执行的操作。
    """
    response.headers['ETag'] = result[1]
    response.headers['Cache-Control'] = 'no-store'
    return result[0]


@router.get('', response_model=ReassessmentResponse)
def read(
    response: Response,
    task_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: ReassessmentService = Depends(get_service),
) -> ReassessmentResponse:
    """对应审稿人读取本人复评及有效窗口。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        task_id: 目标审稿任务的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前复评建议、有效期限及审稿人可执行的操作。
    """
    return respond(response, service.process(task_id, user['id']))


@router.put(
    '',
    response_model=ReassessmentResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def save(
    data: ReassessmentForm,
    response: Response,
    task_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: ReassessmentService = Depends(get_service),
) -> ReassessmentResponse:
    """完整保存最终建议及理由，修改不覆盖初审。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        task_id: 目标审稿任务的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        当前复评建议、有效期限及审稿人可执行的操作。
    """
    return respond(
        response,
        service.process(task_id, user['id'], data, expected_etag),
    )
