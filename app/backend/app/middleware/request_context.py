"""请求 ID 与访问日志中间件。"""
import logging
import time
import uuid

from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger("crossborder.access")


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        request.state.request_id = request_id
        started = time.time()
        response = await call_next(request)
        elapsed = int((time.time() - started) * 1000)
        response.headers["X-Request-ID"] = request_id
        logger.info("%s %s -> %s (%dms) rid=%s", request.method, request.url.path,
                    response.status_code, elapsed, request_id)
        return response
