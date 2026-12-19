"""
仅供自然语言查询 Agent（M3）使用的只读数据库会话。

双重保险：
1. 配置了 ``READONLY_DATABASE_URL`` 时使用专用只读账号。
2. 本引擎的每个连接都强制 ``readonly=True``（PostgreSQL 会话级只读），
   绝不作用于共享的业务引擎。
"""
from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine

from app.core.config import get_settings

_readonly_engine: Engine | None = None


def _build_engine() -> Engine:
    settings = get_settings()
    url = (settings.READONLY_DATABASE_URL or "").strip() or settings.DATABASE_URL
    engine = create_engine(url, pool_pre_ping=True)

    @event.listens_for(engine, "connect")
    def _pg_readonly(dbapi_conn, _record):  # pragma: no cover —— 方言钩子
        # 会话级只读：任何写语句都会被 PostgreSQL 直接拒绝
        dbapi_conn.set_session(readonly=True, autocommit=False)

    return engine


def get_readonly_engine() -> Engine:
    global _readonly_engine
    if _readonly_engine is None:
        _readonly_engine = _build_engine()
    return _readonly_engine


def reset_readonly_engine() -> None:
    global _readonly_engine
    if _readonly_engine is not None:
        _readonly_engine.dispose()
    _readonly_engine = None


@contextmanager
def readonly_session():
    from sqlalchemy.orm import sessionmaker
    maker = sessionmaker(autocommit=False, autoflush=False, bind=get_readonly_engine())
    session = maker()
    try:
        yield session
    finally:
        session.close()

def readonly_status() -> dict:
    """只读库当前状态（供 /api/v1/service-status 使用）。"""
    settings = get_settings()
    dedicated = bool((settings.READONLY_DATABASE_URL or "").strip())
    return {
        "enforced": True,
        "mode": "dedicated_account" if dedicated else "same_account_session_readonly",
        "readonly_url_configured": dedicated,
        "engine": "postgresql",
        "note": None if dedicated else "未配置独立只读账号，使用主库账号 + 会话级只读",
    }
