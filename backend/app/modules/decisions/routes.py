from fastapi import APIRouter, Depends, Header, Path, Request, Response

from app.modules.auth.dependencies import get_current_user, require_csrf, require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.decisions.schemas import AuthorDecision, DecisionForm, DecisionResponse, ExitForm
from app.modules.decisions.service import DecisionService

router = APIRouter(prefix='/api', tags=['录用决定'])


def get_service(request: Request) -> DecisionService:
    """从 app.state 取得录用决定服务。"""
    return request.app.state.decision_service


def respond(response: Response, result: tuple[DecisionResponse, str]) -> DecisionResponse:
    """统一为管理端响应写入 ETag 乐观锁版本与禁缓存头。"""
    response.headers['ETag'] = result[1]
    response.headers['Cache-Control'] = 'no-store'
    return result[0]


@router.get('/manage/conferences/{conference_id}/papers/{paper_id}/decision', response_model=DecisionResponse)
def managed(
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    paper_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: DecisionService = Depends(get_service),
) -> DecisionResponse:
    """管理员读取论文复评汇总、当前决定与乐观锁版本。"""
    return respond(response, service.managed(conference_id, paper_id, user['id']))


@router.put(
    '/manage/conferences/{conference_id}/papers/{paper_id}/decision',
    response_model=DecisionResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def confirm(
    data: DecisionForm,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    paper_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: DecisionService = Depends(get_service),
) -> DecisionResponse:
    """管理员在复评截止后确认或修改录用决定（缺失意见须显式知晓）。"""
    return respond(response, service.managed(conference_id, paper_id, user['id'], data, expected_etag))


@router.post(
    '/manage/conferences/{conference_id}/papers/{paper_id}/exit',
    response_model=DecisionResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def exit_paper(
    data: ExitForm,
    response: Response,
    conference_id: int = Path(ge=1, le=9223372036854775807),
    paper_id: int = Path(ge=1, le=9223372036854775807),
    expected_etag: str = Header(..., alias='If-Match'),
    user: SessionUser = Depends(get_current_user),
    service: DecisionService = Depends(get_service),
) -> DecisionResponse:
    """管理员为已发布录用的论文办理退出，保留原录用决定记录。"""
    return respond(
        response,
        service.managed(conference_id, paper_id, user['id'], expected_etag=expected_etag, exit_reason=data.reason),
    )


@router.get('/papers/{paper_id}/decision', response_model=AuthorDecision)
def author(
    response: Response,
    paper_id: int = Path(ge=1, le=9223372036854775807),
    user: SessionUser = Depends(get_current_user),
    service: DecisionService = Depends(get_service),
) -> AuthorDecision:
    """论文提交人查看已发布的录用结果。"""
    response.headers['Cache-Control'] = 'no-store'
    return service.author(paper_id, user['id'])
