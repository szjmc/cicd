"""CrossBorder AI Hub —— FastAPI 应用入口。"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.exceptions import AppException, app_exception_handler, generic_exception_handler, http_exception_handler
from app.middleware.request_context import RequestContextMiddleware
from app.core.exceptions import error_response
from app.infrastructure.llm import LlmNotConfigured

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("crossborder")

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.infrastructure.database.session import init_db, new_session
    from app.services.menu_permission_catalog import ensure_menu_permission_catalog
    init_db()
    db = new_session()
    try:
        ensure_menu_permission_catalog(db)
    finally:
        db.close()
    logger.info("Database tables and three-level menu permissions ensured")
    yield
    logger.info("Shutdown complete")


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="AI 跨境电商中枢平台 - 公共底座 + 七大 Agent",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.CORS_ORIGINS.split(",") if o.strip()] or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(RequestContextMiddleware)

app.add_exception_handler(AppException, app_exception_handler)
app.add_exception_handler(Exception, generic_exception_handler)
from fastapi import HTTPException
app.add_exception_handler(HTTPException, http_exception_handler)


@app.exception_handler(LlmNotConfigured)
async def llm_not_configured_handler(request: Request, exc: LlmNotConfigured):
    """请求了真实 LLM 但没配凭证：明确 503 拒绝，绝不拿 mock 结果冒充。"""
    return JSONResponse(
        status_code=503,
        content=error_response(503, str(exc), getattr(request.state, "request_id", "")),
    )


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422,
                        content=error_response(422, f"参数校验失败: {exc.errors()}",
                                               getattr(request.state, "request_id", "")))


app.include_router(api_router, prefix="/api/v1")


@app.get("/")
def root():
    return {"code": 200, "message": "CrossBorder AI Hub API", "data": {"docs": "/api/docs",
            "health": "/api/v1/health"}, "request_id": ""}
