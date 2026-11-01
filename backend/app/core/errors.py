from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class BusinessError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 422,
                 headers: dict[str, str] | None = None) -> None:
        """记录业务错误，交给统一异常处理函数生成响应。

        code：前端识别的错误码；message：显示给用户的提示。
        status_code：HTTP 状态码；headers：额外响应头，例如 Retry-After。
        """
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.headers = headers or {}


async def handle_business_error(request: Request, error: Exception) -> JSONResponse:
    """把业务异常转换成统一的 JSON 响应。

    request、error 由 FastAPI 传入，分别是当前请求和捕获的异常。
    """
    assert isinstance(error, BusinessError)
    return JSONResponse(
        status_code=error.status_code,
        content={"code": error.code, "message": error.message, "field_errors": {}},
        headers={**error.headers, "Cache-Control": "no-store"},
    )


async def handle_validation_error(request: Request, error: Exception) -> JSONResponse:
    """把请求字段校验错误转换成前端提示。

    request、error 由 FastAPI 传入；返回字段错误及 HTTP 422 响应。
    """
    assert isinstance(error, RequestValidationError)
    # 不把密码等原始输入放进错误响应
    fields = {str(item["loc"][-1]): "请检查字段格式和长度" for item in error.errors()}
    return JSONResponse(status_code=422, content={
        "code": "INVALID_INPUT", "message": "请检查填写的内容", "field_errors": fields,
    }, headers={"Cache-Control": "no-store"})
