from fastapi import APIRouter,Depends,Header,Path,Request,Response
from app.modules.auth.dependencies import get_current_user,require_csrf,require_json_origin
from app.modules.auth.types import SessionUser
from app.modules.decisions.service import DecisionService
from app.modules.decisions.schemas import DecisionForm,ExitForm,DecisionResponse,AuthorDecision

router=APIRouter(prefix='/api',tags=['录用决定'])


def get_service(request: Request) -> DecisionService:
    """取得录用决定服务。"""
    return request.app.state.decision_service


def respond(response: Response,result: tuple[DecisionResponse,str]) -> DecisionResponse:
    """返回管理视图与依据版本。"""
    response.headers['ETag']=result[1]
    response.headers['Cache-Control']='no-store'
    return result[0]


@router.get('/manage/conferences/{conference_id}/papers/{paper_id}/decision',response_model=DecisionResponse)
def managed(response: Response,conference_id: int = Path(ge=1,le=9223372036854775807),paper_id: int = Path(ge=1,le=9223372036854775807),
            user: SessionUser = Depends(get_current_user),service: DecisionService = Depends(get_service)) -> DecisionResponse:
    """管理员读取复评汇总和当前决定。"""
    return respond(response,service.managed(conference_id,paper_id,user['id']))


@router.put('/manage/conferences/{conference_id}/papers/{paper_id}/decision',response_model=DecisionResponse,
            dependencies=[Depends(require_json_origin),Depends(require_csrf)])
def confirm(data: DecisionForm,response: Response,conference_id: int = Path(ge=1,le=9223372036854775807),
            paper_id: int = Path(ge=1,le=9223372036854775807),expected_etag: str = Header(...,alias='If-Match'),
            user: SessionUser = Depends(get_current_user),service: DecisionService = Depends(get_service)) -> DecisionResponse:
    """复评截止后人工确认；缺失意见需要显式知晓。"""
    return respond(response,service.managed(conference_id,paper_id,user['id'],data,expected_etag))


@router.post('/manage/conferences/{conference_id}/papers/{paper_id}/exit',response_model=DecisionResponse,
             dependencies=[Depends(require_json_origin),Depends(require_csrf)])
def exit_paper(data: ExitForm,response: Response,conference_id: int = Path(ge=1,le=9223372036854775807),
               paper_id: int = Path(ge=1,le=9223372036854775807),expected_etag: str = Header(...,alias='If-Match'),
               user: SessionUser = Depends(get_current_user),service: DecisionService = Depends(get_service)) -> DecisionResponse:
    """记录录用后退出原因，不恢复或覆盖原录用决定。"""
    return respond(response,service.managed(conference_id,paper_id,user['id'],expected_etag=expected_etag,exit_reason=data.reason))


@router.get('/papers/{paper_id}/decision',response_model=AuthorDecision)
def author(response: Response,paper_id: int = Path(ge=1,le=9223372036854775807),user: SessionUser = Depends(get_current_user),
           service: DecisionService = Depends(get_service)) -> AuthorDecision:
    """论文提交人查看已发布结果。"""
    response.headers['Cache-Control']='no-store'
    return service.author(paper_id,user['id'])
