"""按「表归属」路由的双库 Session。

原理：SQLAlchemy 的 ``Session`` 本身支持多 bind —— 重写 ``get_bind()``，
根据当前语句涉及的 ``mapper``（ORM）或 ``clause``（Core）里的表名，
查 ``table_ownership`` 决定这次操作走 MySQL 业务主库还是 PostgreSQL 分析库。

这样做的收益：**业务代码一行都不用改**，191 处 ``Depends(get_db)`` 自动分流；
单库部署（两个 URL 都留空）时全部走原来的 ``SessionLocal``，行为与改造前完全一致。

已知边界（写进 docs/数据存储划分与数据同步.md）：
1. **跨库不能做一条 SQL 的 JOIN**：一条语句只能落一个引擎，跨域关联请分两次查询后在内存组装；
2. **没有 2PC**：``commit()`` 会按 bind 依次提交，跨库写入不保证原子提交 —— 所以写操作只落 MySQL，
   分析库由 Outbox/ETL 单向同步；
3. **原生 SQL（``text()``）没有 mapper**，默认路由到业务主库；分析库的原生 SQL 请用
   ``AnalyticsSessionLocal``（见 ``dual.py`` 的 ``get_analytics_db``）。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.infrastructure.database import session as single
from app.infrastructure.database.table_ownership import MYSQL, owner_of

settings = get_settings()

_business_engine = None
_analytics_engine = None
_engines_ready = False


def _init_engines() -> None:
    """懒加载两个引擎：只有配置了 URL 才会真正建立连接池。"""
    global _business_engine, _analytics_engine, _engines_ready
    if _engines_ready:
        return
    from sqlalchemy import create_engine

    from app.infrastructure.database.json_codec import json_serializer

    common = {"pool_pre_ping": True, "pool_size": 10, "max_overflow": 20, "echo": False,
              "json_serializer": json_serializer}
    if getattr(settings, "BUSINESS_DATABASE_URL", ""):
        _business_engine = create_engine(settings.BUSINESS_DATABASE_URL, **common)
    if getattr(settings, "ANALYTICS_DATABASE_URL", ""):
        _analytics_engine = create_engine(settings.ANALYTICS_DATABASE_URL, **common)
    _engines_ready = True


def split_enabled() -> bool:
    """双库模式是否启用（两个 URL 都配置才算完整）。"""
    return bool(getattr(settings, "BUSINESS_DATABASE_URL", "")) and bool(
        getattr(settings, "ANALYTICS_DATABASE_URL", ""))


def engine_for_table(table_name: str | None):
    """按表归属返回引擎；未启用双库或表名未知时回落到单库引擎。"""
    if not split_enabled():
        return single.engine
    _init_engines()
    if table_name is None:
        # 原生 SQL / 无 mapper：默认业务主库（订单、商品等写库都在这里）
        return _business_engine
    try:
        owner = owner_of(table_name)
    except KeyError:
        return _business_engine
    if owner == MYSQL:
        return _business_engine
    return _analytics_engine


def _table_of(mapper=None, clause=None) -> str | None:
    """从 mapper 或 clause 推断本次操作的第一张表。"""
    if mapper is not None:
        # 注意：Table/FromClause 的 __bool__ 会抛错，这里一律用 is not None 判断，不能写 `or`
        table = getattr(mapper, "local_table", None)
        if table is None:
            table = getattr(mapper, "persist_selectable", None)
        if table is not None:
            return getattr(table, "name", None)
    if clause is not None:
        # DML（Insert / Update / Delete）：语句自己就带 .table，且 _from_objects 是空的，
        # 必须先取这个，否则会一路回落到默认 bind（业务主库）——分析库的写入会打到 MySQL 并报
        # 1146 Table doesn't exist（实测于 scripts/verify_split_routing.py）。
        table = getattr(clause, "table", None)
        if table is not None:
            name = getattr(table, "name", None)
            if name:
                return name
        # Select：_from_objects 在 2.0 里同样为空，要问 get_final_froms()
        for obj in getattr(clause, "get_final_froms", lambda: [])():
            name = getattr(obj, "name", None)
            if name:
                return name
        objects = getattr(clause, "_from_objects", None)
        if objects is None:
            objects = []
        for obj in objects:
            name = getattr(obj, "name", None)
            if name:
                return name
        for col in getattr(clause, "get_children", lambda: [])():
            table = getattr(col, "table", None)
            if table is not None:
                return getattr(table, "name", None)
    return None


class RoutingSession(Session):
    """按表归属自动选择引擎的 Session（单库模式下等同于普通 Session）。"""

    def get_bind(self, mapper=None, clause=None, bind=None, **kwargs):  # noqa: D102 —— 继承自 SQLAlchemy
        if bind is not None:
            return bind
        table = _table_of(mapper, clause)
        return engine_for_table(table)


def make_session_factory():
    """返回适用于当前模式的 sessionmaker（双库 → RoutingSession，单库 → 原 SessionLocal）。"""
    if not split_enabled():
        return single.SessionLocal
    from sqlalchemy.orm import sessionmaker

    _init_engines()
    return sessionmaker(
        class_=RoutingSession,
        autocommit=False,
        autoflush=False,
        bind=_business_engine,          # 默认 bind 给业务主库，具体语句由 get_bind 覆盖
    )
