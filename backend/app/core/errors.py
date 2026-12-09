"""提供应用配置与数据库访问的异常和接口错误响应。"""

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class BusinessError(Exception):
    """表示可由接口统一转换为用户提示的业务错误。

    Attributes:
        code: 用于程序识别具体业务错误的错误码。
        message: 返回给用户的操作提示。
        status_code: 错误响应使用的 HTTP 状态码。
        headers: 错误响应需要附带的 HTTP 响应头。
    """
    def __init__(self, code: str, message: str, status_code: int = 422,
                 headers: dict[str, str] | None = None) -> None:
        """记录业务错误，交给统一异常处理函数生成响应。

        Args:
            code: 用于程序识别具体业务错误的错误码。
            message: 返回给用户的操作提示。
            status_code: 错误响应使用的 HTTP 状态码。
            headers: 错误响应需要附带的 HTTP 响应头。
        """
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.headers = headers or {}


async def handle_business_error(request: Request, error: Exception) -> JSONResponse:
    """把业务异常转换成统一的 JSON 响应。

    Args:
        request: 当前 HTTP 请求。
        error: 本次捕获、需要返回给调用方的异常或投递错误。

    Returns:
        使用业务异常指定状态码的 JSON 响应，包含业务错误码和提示。
    """
    assert isinstance(error, BusinessError)
    return JSONResponse(
        status_code=error.status_code,
        content={"code": error.code, "message": error.message, "field_errors": {}},
        headers={**error.headers, "Cache-Control": "no-store"},
    )


async def handle_validation_error(request: Request, error: Exception) -> JSONResponse:
    """把请求字段校验错误转换成前端提示。

    Args:
        request: 当前 HTTP 请求。
        error: 本次捕获、需要返回给调用方的异常或投递错误。

    Returns:
        HTTP 422 JSON 响应，包含表单中未通过校验的字段。
    """
    assert isinstance(error, RequestValidationError)
    # 不把密码等原始输入放进错误响应
    fields = {str(item["loc"][-1]): "请检查字段格式和长度" for item in error.errors()}
    return JSONResponse(status_code=422, content={
        "code": "INVALID_INPUT", "message": "请检查填写的内容", "field_errors": fields,
    }, headers={"Cache-Control": "no-store"})
