from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/api", tags=["运行状态"])


@router.get("/health")
def get_health(request: Request) -> JSONResponse:
    # 处理状态检查请求
    result = request.app.state.health_service.check()
    return JSONResponse(
        result,
        status_code=200 if result["status"] == "ok" else 503,
        headers={"Cache-Control": "no-store"},
    )
