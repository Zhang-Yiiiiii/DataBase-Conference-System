"""提供论文定稿的 HTTP 接口。"""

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
from app.core.constants import MAX_BIGINT

router = APIRouter(prefix='/api', tags=['定稿与检查'])


def get_service(request: Request) -> FinalService:
    """获取供作者交稿和管理员检查使用的定稿服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        应用为当前业务接口配置的服务实例。
    """
    return request.app.state.final_service


@router.get('/papers/{paper_id}/final', response_model=FinalResponse)
def read(
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: FinalService = Depends(get_service),
) -> FinalResponse:
    """论文提交人查看当前定稿与原稿锁定的署名信息。

    Args:
        paper_id: 目标论文的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        论文当前的定稿内容、检查记录及对应的操作权限。
    """
    return service.read(paper_id, user['id'])


@router.put(
    '/papers/{paper_id}/final',
    response_model=FinalResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def submit(
    data: FinalSubmit,
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: FinalService = Depends(get_service),
) -> FinalResponse:
    """录用作者正式提交定稿并等待会议管理员检查。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        paper_id: 目标论文的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        论文当前的定稿内容、检查记录及对应的操作权限。
    """
    return service.submit(paper_id, user['id'], data)


@router.post(
    '/papers/{paper_id}/final/files',
    response_model=FileUploaded,
    status_code=201,
    dependencies=[Depends(require_upload_origin), Depends(require_csrf)],
)
def upload(
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    purpose: PaperFilePurpose = Query(),
    file: UploadFile = File(),
    user: SessionUser = Depends(get_current_user),
    service: FinalService = Depends(get_service),
) -> FileUploaded:
    """定稿开放填写时上传文件；上传成功后还需正式提交。

    Args:
        paper_id: 目标论文的编号。
        purpose: 上传文件的用途，文件格式和大小限制随用途变化。
        file: 用户上传的原始文件。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        已上传文件的编号、原始文件名、实际格式及大小。
    """
    return service.upload(paper_id, user['id'], purpose, file.filename, file.file)


@router.get(
    '/manage/conferences/{conference_id}/papers/{paper_id}/final',
    response_model=FinalResponse,
)
def managed(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: FinalService = Depends(get_service),
) -> FinalResponse:
    """本会议管理员读取当前定稿和检查历史。

    Args:
        conference_id: 目标会议的编号。
        paper_id: 目标论文的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        论文当前的定稿内容、检查记录及对应的操作权限。
    """
    return service.read(paper_id, user['id'], conference_id)


@router.post(
    '/manage/conferences/{conference_id}/papers/{paper_id}/final/checks',
    response_model=FinalResponse,
    dependencies=[Depends(require_json_origin), Depends(require_csrf)],
)
def check(
    data: FinalCheckInput,
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: FinalService = Depends(get_service),
) -> FinalResponse:
    """检查当前待检查轮次，退回时保存原因和修改期限。

    Args:
        data: 此次请求中待校验并处理的业务表单。
        conference_id: 目标会议的编号。
        paper_id: 目标论文的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        论文当前的定稿内容、检查记录及对应的操作权限。
    """
    return service.check(conference_id, paper_id, user['id'], data)


@router.get('/papers/{paper_id}/final/checks', response_model=list[FinalCheck])
def history(
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: FinalService = Depends(get_service),
) -> list[FinalCheck]:
    """论文提交人查看定稿历次检查结果及反馈意见。

    Args:
        paper_id: 目标论文的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        符合业务查询条件的记录列表，无匹配时返回空列表。
    """
    return service.read(paper_id, user['id']).checks


@router.get(
    '/manage/conferences/{conference_id}/papers/{paper_id}/final/checks',
    response_model=list[FinalCheck],
)
def managed_history(
    conference_id: int = Path(ge=1, le=MAX_BIGINT),
    paper_id: int = Path(ge=1, le=MAX_BIGINT),
    user: SessionUser = Depends(get_current_user),
    service: FinalService = Depends(get_service),
) -> list[FinalCheck]:
    """本会议管理员查看各轮检查结论。

    Args:
        conference_id: 目标会议的编号。
        paper_id: 目标论文的编号。
        user: 当前认证用户或用于本次操作的用户资料。
        service: 路由使用的业务服务。

    Returns:
        符合业务查询条件的记录列表，无匹配时返回空列表。
    """
    return service.read(paper_id, user['id'], conference_id).checks
