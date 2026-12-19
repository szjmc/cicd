"""双库引擎（MySQL 业务主库 / PostgreSQL 分析库）与会话工厂。

背景：从 2026-11-18 起存储按业务域拆分（见 ``table_ownership``）：

- **MySQL 业务主库**：用户/角色/权限、商品/SKU、订单、库存、供应商、采购订单、业务操作记录；
- **PostgreSQL 分析库**：销售历史、预测任务/结果、算法评估、模型运行记录、分析宽表。

兼容策略：``BUSINESS_DATABASE_URL`` / ``ANALYTICS_DATABASE_URL`` 任一为空时，
对应会话工厂回退到单库的 ``SessionLocal``（即全部表都在同一个 PostgreSQL），
这样老部署、pytest、冒烟脚本都不受影响；逐个模块割接时再把对应开关打开。
"""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.infrastructure.database.json_codec import json_serializer
from app.infrastructure.database.session import SessionLocal, engine as single_engine

settings = get_settings()

_POOL = {"pool_pre_ping": True, "pool_size": 5, "max_overflow": 10, "echo": False,
         "json_serializer": json_serializer}

#: MySQL 业务主库引擎；未配置时为 None（单库模式）
business_engine = (
    create_engine(settings.BUSINESS_DATABASE_URL, **_POOL)
    if getattr(settings, "BUSINESS_DATABASE_URL", "")
    else None
)

#: PostgreSQL 分析库引擎；未配置时为 None（单库模式）
analytics_engine = (
    create_engine(settings.ANALYTICS_DATABASE_URL, **_POOL)
    if getattr(settings, "ANALYTICS_DATABASE_URL", "")
    else None
)

BusinessSessionLocal = (
    sessionmaker(autocommit=False, autoflush=False, bind=business_engine)
    if business_engine is not None
    else SessionLocal
)
AnalyticsSessionLocal = (
    sessionmaker(autocommit=False, autoflush=False, bind=analytics_engine, expire_on_commit=False)
    if analytics_engine is not None
    else SessionLocal
)


def get_business_db() -> Iterator[Session]:
    """业务主库会话（写操作、事务一致性都在这里）。"""
    db = BusinessSessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_analytics_db() -> Iterator[Session]:
    """分析库会话（只读副本；不允许在这里写业务数据）。"""
    db = AnalyticsSessionLocal()
    try:
        yield db
    finally:
        db.close()


def split_mode() -> dict:
    """当前存储模式摘要，供 /service-status 与文档对照使用。"""
    return {
        "mode": "split" if (business_engine is not None or analytics_engine is not None) else "single",
        "business": {
            "configured": business_engine is not None,
            "dialect": business_engine.dialect.name if business_engine is not None else "postgresql",
        },
        "analytics": {
            "configured": analytics_engine is not None,
            "dialect": analytics_engine.dialect.name if analytics_engine is not None else "postgresql",
        },
    }


def ping(which: str = "analytics") -> dict:
    """连通性探针：返回 {ok, dialect, detail}，用于部署自检与监控。"""
    eng = analytics_engine if which == "analytics" else business_engine
    eng = eng or single_engine
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"ok": True, "target": which, "dialect": eng.dialect.name}
    except Exception as exc:  # noqa: BLE001 —— 探针要把异常转成结构化结果
        return {"ok": False, "target": which, "dialect": eng.dialect.name, "detail": str(exc)[:200]}
