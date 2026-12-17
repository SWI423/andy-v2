from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ApiError(Exception):
    """业务错误：按 P3 统一错误体 {code, message, field?} 返回。"""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        field: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.field = field


def _error_json(
    status_code: int, code: str, message: str, field: str | None = None
) -> JSONResponse:
    body: dict[str, str] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return JSONResponse(status_code=status_code, content=body)


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return _error_json(exc.status_code, exc.code, exc.message, exc.field)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        field: str | None = None
        errors = exc.errors()
        if errors:
            loc = errors[0].get("loc", ())
            parts = [str(p) for p in loc if p not in ("body", "query", "path")]
            field = ".".join(parts) or None
        # P3-D3：FastAPI 默认 422 统一映射为 400 VALIDATION_ERROR
        return _error_json(400, "VALIDATION_ERROR", "请求参数不合法", field)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return _error_json(404, "NOT_FOUND", "接口不存在")
        if exc.status_code == 405:
            return _error_json(405, "METHOD_NOT_ALLOWED", "请求方法不允许")
        return _error_json(exc.status_code, "HTTP_ERROR", str(exc.detail))

    @app.exception_handler(Exception)
    async def handle_unexpected(_request: Request, _exc: Exception) -> JSONResponse:
        # P3 错误码表：INTERNAL_ERROR 500（不把内部异常细节暴露给调用方）
        return _error_json(500, "INTERNAL_ERROR", "服务内部错误，请稍后重试")
