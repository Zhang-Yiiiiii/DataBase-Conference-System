"""提供运行状态检查的 HTTP 接口。"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/api", tags=["运行状态"])


@router.get("/health")
def get_health(request: Request) -> JSONResponse:
    # 处理状态检查请求
    """检查系统接口和数据库是否可以正常提供服务。

    Args:
        request: 当前 HTTP 请求。

    Returns:
        可由调用方读取状态及详细信息的 JSON 响应。
    """
    result = request.app.state.health_service.check()
    return JSONResponse(
        result,
        status_code=200 if result["status"] == "ok" else 503,
        headers={"Cache-Control": "no-store"},
    )
