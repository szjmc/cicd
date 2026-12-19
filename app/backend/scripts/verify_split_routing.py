#!/usr/bin/env python3
"""双库路由探针（不需要 API 与种子数据，只需要两个库可达）。

证明三件事：
1. 表归属表与 ORM 表集合一致（每个表恰好归一个库，无遗漏、无重叠）；
2. 同一个 Session 对不同归属的表，真的把语句发到不同的物理库；
3. 原生 ``text()`` 默认落业务主库（MySQL），分析库读写要用 ``get_analytics_db``。

用法（两个 URL 都在环境变量里给出后运行）：
    cd backend
    BUSINESS_DATABASE_URL="mysql+pymysql://cb:cb_pass_123@127.0.0.1:3307/crossborder_biz" \
    ANALYTICS_DATABASE_URL="postgresql+psycopg2://postgres@127.0.0.1:5433/crossborder_analytics" \
    python3 scripts/verify_split_routing.py

脚本自带清理：写入的行在结束时删除，不污染两个库。
"""
from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, delete, insert, select, text  # noqa: E402

from app.infrastructure.database import routing  # noqa: E402
from app.infrastructure.database.session import Base  # noqa: E402
from app.infrastructure.database.table_ownership import (  # noqa: E402
    MYSQL, POSTGRES, MYSQL_TABLES, POSTGRES_TABLES, owner_of,
)
from app.models import __all__  # noqa: F401,E402 —— 注册 ORM 表

results: list[tuple[bool, str, str]] = []


def check(ok: bool, name: str, detail: str = "") -> None:
    results.append((ok, name, detail))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail and not ok else ""))


def main() -> int:
    biz_url = os.getenv("BUSINESS_DATABASE_URL", "")
    ana_url = os.getenv("ANALYTICS_DATABASE_URL", "")
    if not biz_url or not ana_url:
        print("需要同时设置 BUSINESS_DATABASE_URL 与 ANALYTICS_DATABASE_URL")
        return 2

    # ---------------- 1. 归属一致性
    mysql_tables = {t for g in MYSQL_TABLES.values() for t in g}
    pg_tables = {t for g in POSTGRES_TABLES.values() for t in g}
    orm = set(Base.metadata.tables)
    check(not (mysql_tables & pg_tables), "归属无重叠", str(mysql_tables & pg_tables)[:120])
    check(orm == (mysql_tables | pg_tables), "ORM 表全部有归属",
          f"未归属={sorted(orm - mysql_tables - pg_tables)[:5]} 归属了但不存在={sorted((mysql_tables | pg_tables) - orm)[:5]}")
    print(f"     MySQL {len(mysql_tables)} 张 / PostgreSQL {len(pg_tables)} 张 / 合计 {len(orm)} 张")

    # ---------------- 2. 引擎路由
    check(routing.split_enabled(), "双库模式已启用（两个 URL 都非空）")
    check(routing.engine_for_table("users").dialect.name == "mysql", "users → MySQL",
          routing.engine_for_table("users").dialect.name)
    check(routing.engine_for_table("forecast_results").dialect.name == "postgresql",
          "forecast_results → PostgreSQL", routing.engine_for_table("forecast_results").dialect.name)
    check(routing.engine_for_table(None).dialect.name == "mysql", "原生 SQL 默认 → MySQL",
          routing.engine_for_table(None).dialect.name)
    check(owner_of("env_sources") == MYSQL and owner_of("forecast_tasks") == POSTGRES,
          "D1–D7 事件表归 MySQL、预测表归 PostgreSQL")

    # ---------------- 3. 同一个 Session 分头写
    Session = routing.make_session_factory()
    orgs = Base.metadata.tables["organizations"]
    models = Base.metadata.tables["forecast_model_definitions"]
    marker = "SPLIT-PROBE"
    now = datetime.now()
    sess = Session()
    try:
        sess.execute(delete(orgs).where(orgs.c.code == marker))
        sess.execute(delete(models).where(models.c.code == marker))
        sess.execute(insert(orgs).values(name="双库探针", code=marker, is_active=True,
                                         created_at=now, updated_at=now))
        sess.commit()
        sess.execute(insert(models).values(code=marker, name="双库探针", model_type="PROBE",
                                          version="v0", is_enabled=False, org_id=0,
                                          created_at=now, updated_at=now))
        sess.commit()

        # 用原生连接分别到两个库核对物理落点
        my = create_engine(biz_url)
        pg = create_engine(ana_url)
        with my.connect() as c:
            in_mysql = c.execute(text("SELECT COUNT(*) FROM organizations WHERE code=:m"),
                                 {"m": marker}).scalar()
            mysql_has_models = c.execute(text(
                "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE() "
                "AND table_name='forecast_model_definitions'")).scalar()
        with pg.connect() as c:
            in_pg = c.execute(text("SELECT COUNT(*) FROM forecast_model_definitions WHERE code=:m"),
                              {"m": marker}).scalar()
            pg_has_orgs = c.execute(text(
                "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='public' "
                "AND table_name='organizations'")).scalar()
        check(in_mysql == 1, "organizations 写入真的落在 MySQL", f"count={in_mysql}")
        check(in_pg == 1, "forecast_model_definitions 写入真的落在 PostgreSQL", f"count={in_pg}")
        check(mysql_has_models == 0, "MySQL 里没有分析库的表（说明没有误建）", f"found={mysql_has_models}")
        check(pg_has_orgs == 0, "分析库里没有业务主库的表（说明没有误建）", f"found={pg_has_orgs}")

        # 读回：同一个 Session 分别读两侧
        n_org = sess.execute(select(orgs.c.code).where(orgs.c.code == marker)).all()
        n_model = sess.execute(select(models.c.code).where(models.c.code == marker)).all()
        check(len(n_org) == 1 and len(n_model) == 1, "同一 Session 跨库读回正常",
              f"orgs={len(n_org)} models={len(n_model)}")

        # 原生 SQL 默认走业务库
        r = sess.execute(text("SELECT DATABASE()")).scalar()
        check(r == "crossborder_biz", "text() 原生 SQL 默认落 MySQL", str(r))
    finally:
        try:
            sess.execute(delete(orgs).where(orgs.c.code == marker))
            sess.execute(delete(models).where(models.c.code == marker))
            sess.commit()
        finally:
            sess.close()

    # ---------------- 4. 缺失表的硬伤（如果 MySQL 侧 DDL 落后于归属表）
    my = create_engine(biz_url)
    with my.connect() as c:
        existing = {r[0] for r in c.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema=DATABASE()"))}
    missing = sorted(mysql_tables - existing)
    check(not missing, f"MySQL 侧表齐全（应 {len(mysql_tables)} 张，实有 {len(existing)} 张）",
          f"缺 {len(missing)} 张：{missing[:8]}")
    if missing:
        print(f"     ⚠️ 缺表清单（{len(missing)}）：{', '.join(missing)}")

    ok = sum(1 for r in results if r[0])
    print(f"\n{ok}/{len(results)} checks passed")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
