#!/usr/bin/env python3
"""把已有沙箱快照里的“近月购买提示”回填成按月观测点（用于销量走势图）。

只使用快照里已经存下来的原文与观测日期，不做任何推算或补值；
同月同 ASIN 保留观测日期最新的一条。与爬虫写入使用同一张表与同一套解析。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from amazonCrawler.db import upsert_monthly_signal  # noqa: E402
from amazonCrawler.parser import parse_monthly_purchase_signal  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description='回填按月购买提示观测点')
    ap.add_argument('--sqlite', default='backend/var/preview/amazon.sqlite3')
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()

    path = Path(args.sqlite).resolve()
    if not path.is_file():
        print(f'找不到沙箱库：{path}')
        return 1
    engine = create_engine(f'sqlite:///{path}')
    try:
        conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            'SELECT asin, snapshot_date, url, snapshot_data FROM amazon_product_snapshot ORDER BY asin, snapshot_date'
        ).fetchall()
        conn.close()
        written, skipped = 0, 0
        for row in rows:
            data = json.loads(row['snapshot_data']) if row['snapshot_data'] else {}
            badge = data.get('purchase_badge_last_month')
            if not badge:
                skipped += 1
                continue
            signal = parse_monthly_purchase_signal(badge)
            if not signal:
                skipped += 1
                continue
            month = str(row['snapshot_date'])[:7]
            if args.dry_run:
                print(f'{row["asin"]} {month} >= {signal["lower_bound"]}  {signal["label"]}')
                continue
            observed = date.fromisoformat(str(row['snapshot_date'])[:10])
            upsert_monthly_signal(engine, row['asin'], month, signal['lower_bound'], signal['label'],
                                  'pdp', row['url'] or f'https://www.amazon.com/dp/{row["asin"]}',
                                  observed)
            written += 1
        print(f'完成：写入 {written} 条月度观测点，跳过 {skipped} 条（无购买提示或无法结构化）')
        return 0
    finally:
        engine.dispose()


if __name__ == '__main__':
    raise SystemExit(main())
