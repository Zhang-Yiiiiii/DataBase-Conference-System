"""提供录用决定的 HTTP 接口。"""

from fastapi import APIRouter, Depends, Header, Path, Request, Response

from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.decisions.schemas import AuthorDecision, DecisionForm, DecisionResponse, ExitForm
from app.modules.decisions.service import DecisionService
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api', tags=['录用决定'])


def get_service(request: Request) -> DecisionService:
    """从 app.state 取得录用决定服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.decision_service


def respond(response: Response, result: tuple[DecisionResponse, str]) -> DecisionResponse:
    """统一为管理端响应写入 ETag 乐观锁版本与禁缓存头。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        result: 本次提交、校验或检查所得的业务结果。

    Returns:
        论文录用依据、当前决定和管理员可执行的操作。
    """
    response.headers['ETag'] = result[1]
    response.headers['Cache-Control'] = 'no-store'
    return result[0]


@router.get('/manage/conferences/{conference_id}/papers/{paper_id}/decision', response_model=DecisionResponse)
def managed(
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: DecisionService = Depends(get_service),
) -> DecisionResponse:
    """管理员读取论文复评汇总、当前决定与乐观锁版本。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        paper_id: 目标论文的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        论文录用依据、当前决定和管理员可执行的操作。
    """
    return respond(response, service.managed(conference_id, paper_id, user['id']))


@router.put(
    '/manage/conferences/{conference_id}/papers/{paper_id}/decision',
    response_model=DecisionResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def confirm(
    data: DecisionForm,
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: DecisionService = Depends(get_service),
) -> DecisionResponse:
    """管理员在复评截止后确认或修改录用决定（缺失意见须显式知晓）。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        paper_id: 目标论文的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        论文录用依据、当前决定和管理员可执行的操作。
    """
    return respond(response, service.managed(conference_id, paper_id, user['id'], data, expected_etag))


@router.post(
    '/manage/conferences/{conference_id}/papers/{paper_id}/exit',
    response_model=DecisionResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def exit_paper(
    data: ExitForm,
    response: Response,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: DecisionService = Depends(get_service),
) -> DecisionResponse:
    """管理员为已发布录用的论文办理退出，保留原录用决定记录。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        conference_id: 目标会议的编号。
        paper_id: 目标论文的编号。
        expected_etag: 调用方上次读取记录时得到的编辑版本。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        论文录用依据、当前决定和管理员可执行的操作。
    """
    return respond(
        response,
        service.managed(conference_id, paper_id, user['id'], expected_etag=expected_etag, exit_reason=data.reason),
    )


@router.get('/papers/{paper_id}/decision', response_model=AuthorDecision)
def author(
    response: Response,
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: DecisionService = Depends(get_service),
) -> AuthorDecision:
    """论文提交人查看已发布的录用结果。

    Args:
        response: 当前 HTTP 响应，用于设置会话、版本和缓存控制。
        paper_id: 目标论文的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        作者可查看的已发布录用决定、理由和时间。
    """
    response.headers['Cache-Control'] = 'no-store'
    return service.author(paper_id, user['id'])
