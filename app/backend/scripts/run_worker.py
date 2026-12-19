"""
独立 worker 进程：事务型 outbox 消费者。

用法：
    python -m scripts.run_worker              # 常驻运行（每 OUTBOX_POLL_SECONDS 轮询一次）
    python -m scripts.run_worker --once       # 排空一批后退出（CI / 冒烟测试）
    python -m scripts.run_worker --seconds 30 # 限时运行
"""
import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import get_settings  # noqa: E402 —— 忽略"导入不在文件顶部"检查
from app.infrastructure.database.session import (  # noqa: E402 —— 忽略"导入不在文件顶部"检查
    init_db, new_session,
)
from app.infrastructure.outbox.worker import drain_once, run_forever, stats  # noqa: E402 —— 忽略"导入不在文件顶部"检查


def main() -> int:
    parser = argparse.ArgumentParser(description="CrossBorder AI Hub worker")
    parser.add_argument("--once", action="store_true", help="drain a single batch then exit")
    parser.add_argument("--seconds", type=float, default=None, help="bounded run time")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    settings = get_settings()
    logging.info("worker boot: db=%s storage=%s outbox poll=%ss batch=%s",
                 settings.DATABASE_URL.split(":")[0], settings.STORAGE_PROVIDER,
                 settings.OUTBOX_POLL_SECONDS, settings.OUTBOX_BATCH_SIZE)

    init_db()

    if args.once:
        results = drain_once()
        db = new_session()
        try:
            summary = stats(db)
        finally:
            db.close()
        print(json.dumps({"processed": results, "stats": summary}, ensure_ascii=False, indent=2))
        return 0

    summary = run_forever(stop_after=args.seconds)
    db = new_session()
    try:
        summary["stats"] = stats(db)
    finally:
        db.close()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
