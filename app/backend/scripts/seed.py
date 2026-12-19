"""CLI: 初始化数据库结构并写入演示组织 + 真实业务记录（示例业务数据标记 MOCK）。

用法:
    cd backend
    python -m scripts.seed             # 幂等：已初始化则跳过
    python -m scripts.seed --force     # 删表重建后写入（危险，仅开发 / 测试环境）
    python -m scripts.seed --reset     # 同上（保留为别名）
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.infrastructure.database.session import (  # noqa: E402 —— 忽略"导入不在文件顶部"检查
    init_db, new_session,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="CrossBorder AI Hub seed")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--force", action="store_true",
                       help="drop all tables and recreate before seeding")
    group.add_argument("--reset", action="store_true",
                       help="drop all tables and recreate before seeding")
    args = parser.parse_args()

    if args.force or args.reset:
        import app.models  # noqa: F401 —— 把所有表注册到 Base.metadata
        from sqlalchemy import text  # noqa: WPS433 —— 允许函数内导入
        from app.infrastructure.database.session import Base, engine  # noqa: WPS433 —— 允许函数内导入
        # 先删视图（skus 依赖 product_skus），再删表
        with engine.begin() as conn:
            conn.execute(text("DROP VIEW IF EXISTS skus CASCADE"))
        Base.metadata.drop_all(bind=engine)
        print("[seed] dropped all tables")

    init_db()
    from app.services.seed_service import seed_all

    db = new_session()
    try:
        # 幂等：不带 --force 时，已初始化就直接跳过（seed_all 内部会判断）。
        summary = seed_all(db, force=bool(args.force or args.reset))
    finally:
        db.close()

    print("[seed] summary:")
    for key, value in (summary or {}).items():
        print(f"  - {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
