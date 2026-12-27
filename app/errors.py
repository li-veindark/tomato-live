import logging

from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from pydantic import BaseModel

class ErrorDetail(BaseModel):
    code: str
    message: str

class ErrorOut(BaseModel):
    error: ErrorDetail

log = logging.getLogger("app")

CODES = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    422: "INVALID_INPUT",
    429: "TOO_MANY_REQUESTS",
    500: "SERVER_ERROR",
}

def error_response(status, message, headers=None):
    code = CODES.get(status, "ERROR")
    return JSONResponse(
        status_code=status,
        content={"error": {"code": code, "message": message}},          
        headers=headers,
    )

def add_error_handlers(app):
    @app.exception_handler(HTTPException)
    async def http_error(request, error):
        return error_response(error.status_code, error.detail, error.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        first = error.errors()[0]
        field = ".".join(str(part) for part in first["loc"])
        return error_response(422, f"{field}: {first['msg']}")

    @app.exception_handler(Exception)
    async def unexpected_error(request, error):
        log.exception("unexpected error", exc_info=error)
        return error_response(500, "Something went wrong")