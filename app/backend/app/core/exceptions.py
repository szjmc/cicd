"""统一异常处理与错误码。"""
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse


class AppException(Exception):
    def __init__(self, code: int, message: str, status_code: int = 400):
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def success_response(data=None, message: str = "success", request_id: str = ""):
    return {"code": 200, "message": message, "data": data, "request_id": request_id}


def error_response(code: int, message: str, request_id: str = ""):
    return {"code": code, "message": message, "data": None, "request_id": request_id}


async def app_exception_handler(request: Request, exc: AppException):
    return JSONResponse(status_code=exc.status_code, content=error_response(exc.code, exc.message, getattr(request.state, "request_id", "")))


async def http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content=error_response(exc.status_code, str(exc.detail), getattr(request.state, "request_id", "")))


async def generic_exception_handler(request: Request, exc: Exception):
    return JSONResponse(status_code=500, content=error_response(500, f"Internal server error: {exc}", getattr(request.state, "request_id", "")))
