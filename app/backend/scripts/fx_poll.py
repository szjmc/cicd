"""D7 汇率定时取数（可挂 cron / supervisor）。

用法：
    python -m scripts.fx_poll                     # 取一次（USD/CNY、EUR/CNY…）并入库
    python -m scripts.fx_poll --pairs USD/CNY,CNY/USD --dry-run
    python -m scripts.fx_poll --recalc            # 取数后按波动分级自动重算（>3%）

cron 示例（每 30 分钟）：
    */30 * * * * cd /app/backend && DATABASE_URL=... python3 -m scripts.fx_poll --recalc \
        >> /var/log/fx_poll.log 2>&1

原则：行情源不可用时**不写任何数据**，退出码 2；绝不生成模拟值冒充实时汇率。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.infrastructure.database.session import SessionLocal, init_db  # noqa: E402
from app.models import Organization  # noqa: E402
from app.services.fx_service import FX_API_URL, FxService  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="D7 汇率定时取数")
    ap.add_argument("--pairs", default="USD/CNY,CNY/USD,EUR/CNY",
                    help="逗号分隔的币种对，如 USD/CNY,CNY/USD")
    ap.add_argument("--url", default=FX_API_URL)
    ap.add_argument("--dry-run", action="store_true", help="只取数不入库")
    ap.add_argument("--recalc", action="store_true", help=">3% 时自动触发重算")
    args = ap.parse_args()

    pairs = []
    for token in args.pairs.split(","):
        token = token.strip().upper()
        if "/" in token:
            b, q = token.split("/", 1)
            pairs.append((b, q))

    init_db()
    db = SessionLocal()
    exit_code = 0
    try:
        for org in db.query(Organization).all():
            svc = FxService(db, org.id, None, "fx_poll")
            out = svc.fetch_from_api(pairs=pairs, url=args.url, record=not args.dry_run)
            print(json.dumps({"org": org.code, "fetch": out}, ensure_ascii=False,
                             default=str)[:2000])
            if not out.get("ok"):
                exit_code = 2
                continue
            if args.recalc:
                for item in out.get("items") or []:
                    if item.get("id"):
                        res = svc.recalc(rate_id=item["id"], run_async=True)
                        print(json.dumps({"pair": item["pair"], "recalc": res},
                                         ensure_ascii=False, default=str)[:1200])
    finally:
        db.close()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
