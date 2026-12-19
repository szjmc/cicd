"""按 SQLAlchemy 模型**补齐**数据库结构：缺表建表、缺列加列。

解决「从旧备份恢复」的场景：`scripts/rebuild_preview_db.sh` 恢复的是**某个时点**的
快照，之后新增的表/列不在里面。只 restore 会出现：

* ``column bi_metric_definitions.platform_code does not exist`` → 接口 500；
* 新的观测表不存在 → 采集结果无处落库。

为什么不直接 ``alembic upgrade head``：恢复出来的库**没有 alembic_version**，
alembic 会从零开始跑所有迁移，在已有表上 CREATE 就冲突了。

本脚本的做法（幂等、只增不删）：
1. ``create_all`` —— 补齐缺失的表；
2. 逐表比对模型列与实际列，缺哪列就 ``ALTER TABLE ... ADD COLUMN``；
3. 把 alembic 版本标记到 head，让后续新增的迁移仍能正常升级。

NOT NULL 且没有默认值的列在非空表上无法直接加 → 退化为可空并打印告警，
不静默失败。

用法::

    python -m scripts.reconcile_schema            # 执行
    python -m scripts.reconcile_schema --dry-run  # 只看将要做什么
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import inspect, text  # noqa: E402

from app.infrastructure.database.session import (Base, SessionLocal,  # noqa: E402
                                                  engine, init_db)
import app.models  # noqa: E402,F401  （确保所有模型都已注册到 Base.metadata）


def _default_sql(col) -> str | None:
    """把列的默认值渲染成 SQL 字面量。

    注意：模型里既有 ``server_default=sa.text("now()")``，也有
    ``default="IMPORT"`` 这种**Python 侧**默认值。后者直接字符串拼接会得到
    ``DEFAULT IMPORT``（没引号）→ PostgreSQL 报
    "cannot use column reference in DEFAULT expression"。必须走字面量渲染。
    """
    from sqlalchemy import literal
    from sqlalchemy.sql.elements import TextClause

    default = col.server_default if col.server_default is not None else col.default
    if default is None:
        return None
    arg = getattr(default, "arg", None)
    if arg is None:
        return None
    if isinstance(arg, TextClause):
        return str(arg)
    try:
        # literal_binds=True：把值内联成字面量，否则会得到 %(param_1)s 占位符。
        return str(literal(arg).compile(dialect=engine.dialect,
                                        compile_kwargs={"literal_binds": True}))
    except Exception:
        return str(arg) if isinstance(arg, str) else None


def _column_ddl(col) -> str:
    """把模型列翻译成 ALTER TABLE ... ADD COLUMN 的片段。"""
    col_type = col.type.compile(engine.dialect)
    frag = f'"{col.name}" {col_type}'
    default = _default_sql(col)
    if default is not None:
        frag += f" DEFAULT {default}"
    if not col.nullable and default is None:
        # 非空且无默认值：非空表上无法直接加，退化为可空并告警。
        frag += " NULL"
    else:
        frag += " NULL" if col.nullable else " NOT NULL"
    return frag


def main() -> int:
    parser = argparse.ArgumentParser(description="按模型补齐数据库结构")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    init_db()   # 补齐缺失的表
    insp = inspect(engine)
    db_tables = set(insp.get_table_names())
    meta_tables = set(Base.metadata.tables)

    added, warned = [], []
    with engine.begin() as conn:
        for name in sorted(meta_tables & db_tables):
            db_cols = {c["name"] for c in insp.get_columns(name)}
            for col in Base.metadata.tables[name].columns:
                if col.name in db_cols:
                    continue
                frag = _column_ddl(col)
                stmt = f'ALTER TABLE "{name}" ADD COLUMN {frag}'
                added.append(f"{name}.{col.name}")
                if not col.nullable and _default_sql(col) is None:
                    warned.append(f"{name}.{col.name}（原本 NOT NULL 且无默认值，已按可空添加）")
                if not args.dry_run:
                    conn.execute(text(stmt))

    # 标记到 head，后续新增迁移照常升级
    if not args.dry_run:
        from alembic import command
        from alembic.config import Config
        cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
        cfg.set_main_option("script_location",
                            str(Path(__file__).resolve().parent.parent / "alembic"))
        command.stamp(cfg, "head")

    print("[reconcile_schema] summary:")
    print(f"  - added_columns: {len(added)}" + (f" -> {added}" if added else ""))
    for w in warned:
        print(f"  ! {w}")
    if args.dry_run:
        print("  (dry-run，未写入)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
