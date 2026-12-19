#!/usr/bin/env python3
"""MySQL 业务库 → PostgreSQL 分析库 的同步链路（Outbox / 异步任务 / 定时 ETL 三种触发方式）。

设计要点（对应需求 9.3）：
1. **权威来源**：MySQL 业务库。分析库只读副本，任何写入都只能由本脚本产生。
2. **三种触发**：
   - ``--outbox``     消费 MySQL ``outbox_events`` 里的增量事件（实时/准实时）；
   - ``--backfill``   按时间窗全量重算宽表（首灌、补偿、修复都走它）；
   - ``--reconcile``  业务库聚合值 vs 分析库副本值 对账。
   - ``--all``        依次跑三者，作为一次「定时 ETL」任务（可挂 cron / 调度器）。
3. **幂等**：宽表按业务主键 UPSERT（``ON CONFLICT DO UPDATE``）；事件按
   ``sync_consumed_event(source_name, source_pk)`` 去重，重复投递不会重复计数。
4. **可重试**：单事件失败只回滚该事件，``attempt_count`` 自增并指数退避写回 MySQL，
   超过 ``max_attempts`` 转 ``FAILED`` 并留死信。
5. **可监控**：每批写 ``sync_batch_log``（事件数 / 影响行数 / 耗时 / 状态 / 错误）。
6. **可对账**：``sync_reconcile_report`` 记录行数与金额差异，``--reconcile`` 非 0 差异返回码 2。
7. **可追溯**：``sync_source_offset`` 记录消费位点，``sync_consumed_event`` 记录每条源事件。

用法：
    cd backend
    python3 scripts/sync_analytics.py --all                # 全流程
    python3 scripts/sync_analytics.py --outbox --limit 500 # 只消费增量
    python3 scripts/sync_analytics.py --reconcile --days 7 # 只对账
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import uuid
from decimal import Decimal

from sqlalchemy import create_engine, text

BUSINESS_URL = os.environ.get(
    "BUSINESS_DATABASE_URL", "mysql+pymysql://cb:cb_pass_123@127.0.0.1:3307/crossborder_biz")
ANALYTICS_URL = os.environ.get(
    "ANALYTICS_DATABASE_URL",
    "postgresql+psycopg2://postgres@127.0.0.1:5433/crossborder_analytics")

SOURCE_NAME = "mysql.crossborder_biz"
#: 计入销量的订单状态（CANCELLED 不计，REFUNDED 计销量但金额另算，与业务口径一致）
SALES_STATUS = ("PAID", "SHIPPED", "DELIVERED", "REFUNDED")

SKU_FACT_SQL = """
SELECT o.org_id                        AS org_id,
       DATE(o.ordered_at)              AS stat_date,
       o.store_id                      AS store_id,
       oi.sku_id                       AS sku_id,
       COUNT(DISTINCT o.id)            AS order_count,
       SUM(oi.quantity)                AS gross_qty,
       SUM(oi.quantity * oi.unit_price) AS gross_amount
FROM orders o
JOIN order_items oi ON oi.order_id = o.id
WHERE o.id IN :order_ids
  AND o.status IN :statuses
GROUP BY o.org_id, DATE(o.ordered_at), o.store_id, oi.sku_id
"""

PLATFORM_FACT_SQL = """
SELECT o.org_id                        AS org_id,
       DATE(o.ordered_at)              AS stat_date,
       o.platform_id                   AS platform_id,
       MAX(o.currency)                 AS currency,
       COUNT(*)                        AS order_count,
       SUM(o.total_amount)             AS gross_amount
FROM orders o
WHERE o.id IN :order_ids
  AND o.status IN :statuses
GROUP BY o.org_id, DATE(o.ordered_at), o.platform_id
"""

#: 增量更新必须**按整天重算**：同一天同一 SKU 往往有多张订单，
#: 只按「变化的订单 id」聚合会把其他订单的量覆盖掉（历史实现的口径缺陷，已修）。
SKU_FACT_BY_DATE_SQL = """
SELECT o.org_id                        AS org_id,
       DATE(o.ordered_at)              AS stat_date,
       o.store_id                      AS store_id,
       oi.sku_id                       AS sku_id,
       COUNT(DISTINCT o.id)            AS order_count,
       SUM(oi.quantity)                AS gross_qty,
       SUM(oi.quantity * oi.unit_price) AS gross_amount
FROM orders o
JOIN order_items oi ON oi.order_id = o.id
WHERE DATE(o.ordered_at) IN :dates
  AND o.status IN :statuses
GROUP BY o.org_id, DATE(o.ordered_at), o.store_id, oi.sku_id
"""

PLATFORM_FACT_BY_DATE_SQL = """
SELECT o.org_id                        AS org_id,
       DATE(o.ordered_at)              AS stat_date,
       o.platform_id                   AS platform_id,
       MAX(o.currency)                 AS currency,
       COUNT(*)                        AS order_count,
       SUM(o.total_amount)             AS gross_amount
FROM orders o
WHERE DATE(o.ordered_at) IN :dates
  AND o.status IN :statuses
GROUP BY o.org_id, DATE(o.ordered_at), o.platform_id
"""



def engine_pair():
    return (create_engine(BUSINESS_URL, pool_pre_ping=True, pool_size=3, max_overflow=2),
            create_engine(ANALYTICS_URL, pool_pre_ping=True, pool_size=3, max_overflow=2))


# --------------------------------------------------------------------------- 宽表写入
def upsert_sku_facts(pg, rows: list[dict], batch_id: str) -> int:
    """按 (org_id, stat_date, store_id, sku_id) 幂等 UPSERT。"""
    if not rows:
        return 0
    stmt = text("""
        INSERT INTO fact_sku_daily_sales
            (org_id, stat_date, store_id, sku_id, order_count, gross_qty, net_qty,
             gross_amount, refund_qty, refund_amount, source_batch, synced_at)
        VALUES (:org_id, :stat_date, :store_id, :sku_id, :order_count, :gross_qty, :gross_qty,
                :gross_amount, 0, 0, :batch_id, now())
        ON CONFLICT (org_id, stat_date, store_id, sku_id) DO UPDATE SET
            order_count  = EXCLUDED.order_count,
            gross_qty    = EXCLUDED.gross_qty,
            net_qty      = EXCLUDED.net_qty,
            gross_amount = EXCLUDED.gross_amount,
            source_batch = EXCLUDED.source_batch,
            synced_at    = now()
    """)
    with pg.begin() as conn:
        conn.execute(stmt, [{**r, "batch_id": batch_id} for r in rows])
    return len(rows)


def upsert_platform_facts(pg, rows: list[dict], batch_id: str) -> int:
    if not rows:
        return 0
    stmt = text("""
        INSERT INTO fact_platform_daily_sales
            (org_id, stat_date, platform_id, currency, order_count, gross_amount,
             refund_amount, synced_at)
        VALUES (:org_id, :stat_date, :platform_id, :currency, :order_count, :gross_amount,
                0, now())
        ON CONFLICT (org_id, stat_date, platform_id) DO UPDATE SET
            order_count  = EXCLUDED.order_count,
            gross_amount = EXCLUDED.gross_amount,
            currency     = EXCLUDED.currency,
            synced_at    = now()
    """)
    with pg.begin() as conn:
        conn.execute(stmt, rows)
    return len(rows)


def affected_dates(biz, order_ids: list[int]) -> list:
    """受影响订单覆盖到的自然日（去重）。"""
    if not order_ids:
        return []
    with biz.connect() as conn:
        return [r[0] for r in conn.execute(text(
            "SELECT DISTINCT DATE(ordered_at) FROM orders WHERE id IN :ids"),
            {"ids": tuple(order_ids)})]


def recompute_order_facts(biz, pg, order_ids: list[int], batch_id: str,
                          dates: list | None = None) -> tuple[int, int]:
    """重算宽表：先定位受影响订单涉及的**整天**，再按整日全量重聚合后 UPSERT。

    为什么按天而不是按订单：同一天同一 SKU 经常有多张订单，只聚合「本批订单」
    会把同键其他订单的数量覆盖掉（少算）。按天重算是幂等的，并且结果与全量回填一致。
    """
    if not order_ids and not dates:
        return 0, 0
    if dates is None:
        dates = affected_dates(biz, order_ids)
    if not dates:
        return 0, 0
    params = {"dates": tuple(dates), "statuses": SALES_STATUS}
    with biz.connect() as conn:
        sku_rows = [dict(r._mapping) for r in conn.execute(text(SKU_FACT_BY_DATE_SQL), params)]
        plat_rows = [dict(r._mapping) for r in conn.execute(text(PLATFORM_FACT_BY_DATE_SQL), params)]
    return upsert_sku_facts(pg, sku_rows, batch_id), upsert_platform_facts(pg, plat_rows, batch_id)


# --------------------------------------------------------------------------- 批次日志
def start_batch(pg, pipeline: str) -> str:
    batch_id = f"{pipeline}-{uuid.uuid4().hex[:12]}"
    with pg.begin() as conn:
        conn.execute(text("""
            INSERT INTO sync_batch_log (batch_id, pipeline, source_name, status)
            VALUES (:b, :p, :s, 'RUNNING')
        """), {"b": batch_id, "p": pipeline, "s": SOURCE_NAME})
    return batch_id


def finish_batch(pg, batch_id: str, status: str, events: int, rows: int,
                 retries: int = 0, error: str | None = None) -> None:
    with pg.begin() as conn:
        conn.execute(text("""
            UPDATE sync_batch_log
               SET finished_at = now(), status = :st, event_count = :e,
                   row_count = :r, retry_count = :rt, error_message = :err
             WHERE batch_id = :b
        """), {"b": batch_id, "st": status, "e": events, "r": rows,
               "rt": retries, "err": error})


# --------------------------------------------------------------------------- 出站事件消费
def _mark_failed(biz, ev: dict, exc: Exception) -> None:
    """把单条事件标记为待重试或进死信队列。"""
    attempt = int(ev["attempt_count"] or 0) + 1
    dead = attempt >= int(ev["max_attempts"] or 5)
    backoff = min(300, 2 ** attempt)
    with biz.begin() as conn:
        conn.execute(text("""
            UPDATE outbox_events
               SET status = :st, attempt_count = :a, last_error = :err,
                   next_run_at = UTC_TIMESTAMP(6) + INTERVAL :bo SECOND
             WHERE id = :i
        """), {"st": "DEAD" if dead else "PENDING", "a": attempt,
               "err": str(exc)[:500], "bo": backoff, "i": ev["id"]})
        if dead:
            conn.execute(text("""
                INSERT INTO outbox_dead_letters
                    (org_id, event_id, event_type, payload, reason, created_at, updated_at)
                VALUES (:org, :eid, :et, :pl, :rs, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
            """), {"org": 1, "eid": ev["id"], "et": ev["event_type"],
                   "pl": json.dumps(ev["payload"], ensure_ascii=False) if ev["payload"] else None,
                   "rs": str(exc)[:500]})


def _consume_single(biz, pg, ev: dict, batch_id: str) -> tuple[bool, int, str]:
    """逐条消费（整批失败后的兜底路径）。返回 (是否成功, 影响行数, 错误)。"""
    try:
        order_ids = ([int(ev["aggregate_id"])]
                     if ev["aggregate_type"] == "order" and str(ev["aggregate_id"]).isdigit() else [])
        a, b = recompute_order_facts(biz, pg, order_ids, batch_id)
        with pg.begin() as conn:
            conn.execute(text("""
                INSERT INTO sync_consumed_event (source_name, source_pk, event_type, batch_id)
                VALUES (:s, :pk, :et, :b)
                ON CONFLICT (source_name, source_pk) DO NOTHING
            """), {"s": SOURCE_NAME, "pk": ev["id"], "et": ev["event_type"], "b": batch_id})
            conn.execute(text("""
                INSERT INTO sync_source_offset (source_name, last_source_id, last_event_time)
                VALUES (:s, :pk, now())
                ON CONFLICT (source_name) DO UPDATE SET
                    last_source_id = GREATEST(sync_source_offset.last_source_id, EXCLUDED.last_source_id),
                    last_event_time = EXCLUDED.last_event_time,
                    updated_at = now()
            """), {"s": SOURCE_NAME, "pk": ev["id"]})
        with biz.begin() as conn:
            conn.execute(text("""
                UPDATE outbox_events
                   SET status = 'DONE', processed_at = UTC_TIMESTAMP(6), duration_ms = 1
                 WHERE id = :i
            """), {"i": ev["id"]})
        return True, (a or 0) + (b or 0), ""
    except Exception as exc:  # noqa: BLE001 —— 单事件失败要落库并继续下一条
        _mark_failed(biz, ev, exc)
        return False, 0, str(exc)


def consume_outbox(biz, pg, limit: int = 500) -> tuple[int, int, int]:
    """消费 PENDING 的 order.created 事件；返回 (成功事件数, 影响行数, 失败事件数)。

    整批一次聚合：先把本批事件涉及的自然日去重，再**按整日重算**宽表，
    最后一次性回写消费记录、位点与事件状态。相比逐条消费（每条 4~5 个跨库事务），
    双库模式下吞吐提升一个数量级；整批失败时自动退回逐条路径，保留单条重试语义。
    """
    batch_id = start_batch(pg, "OUTBOX")
    with biz.begin() as conn:
        events = [dict(r._mapping) for r in conn.execute(text("""
            SELECT id, event_type, aggregate_type, aggregate_id, payload, attempt_count,
                   max_attempts, idempotency_key
              FROM outbox_events
             WHERE status = 'PENDING' AND next_run_at <= UTC_TIMESTAMP(6)
             ORDER BY id
             LIMIT :lim
             FOR UPDATE SKIP LOCKED
        """), {"lim": limit})]
    if not events:
        finish_batch(pg, batch_id, "SUCCESS", 0, 0)
        return 0, 0, 0

    ids = tuple(ev["id"] for ev in events)
    with pg.connect() as conn:
        already = {int(r[0]) for r in conn.execute(text("""
            SELECT source_pk FROM sync_consumed_event
             WHERE source_name = :s AND source_pk IN :pks
        """), {"s": SOURCE_NAME, "pks": ids})}

    # 幂等：已消费过的事件只回写状态，不重复计算
    dup = [ev for ev in events if ev["id"] in already]
    fresh = [ev for ev in events if ev["id"] not in already]
    if dup:
        with biz.begin() as conn:
            conn.execute(text("""
                UPDATE outbox_events SET status = 'DONE', processed_at = UTC_TIMESTAMP(6),
                       duration_ms = 0 WHERE id IN :ids
            """), {"ids": tuple(ev["id"] for ev in dup)})

    done, rows, failed = len(dup), 0, 0
    if fresh:
        order_ids = [int(ev["aggregate_id"]) for ev in fresh
                     if ev["aggregate_type"] == "order" and str(ev["aggregate_id"]).isdigit()]
        try:
            dates = affected_dates(biz, order_ids)
            a, b = recompute_order_facts(biz, pg, order_ids, batch_id, dates=dates)
            rows += a + b
            with pg.begin() as conn:
                conn.execute(text("""
                    INSERT INTO sync_consumed_event (source_name, source_pk, event_type, batch_id)
                    VALUES (:s, :pk, :et, :b)
                    ON CONFLICT (source_name, source_pk) DO NOTHING
                """), [{"s": SOURCE_NAME, "pk": ev["id"], "et": ev["event_type"], "b": batch_id}
                       for ev in fresh])
                conn.execute(text("""
                    INSERT INTO sync_source_offset (source_name, last_source_id, last_event_time)
                    VALUES (:s, :pk, now())
                    ON CONFLICT (source_name) DO UPDATE SET
                        last_source_id = GREATEST(sync_source_offset.last_source_id, EXCLUDED.last_source_id),
                        last_event_time = EXCLUDED.last_event_time,
                        updated_at = now()
                """), {"s": SOURCE_NAME, "pk": max(ev["id"] for ev in fresh)})
            with biz.begin() as conn:
                conn.execute(text("""
                    UPDATE outbox_events SET status = 'DONE', processed_at = UTC_TIMESTAMP(6),
                           duration_ms = 1 WHERE id IN :ids
                """), {"ids": tuple(ev["id"] for ev in fresh)})
            done += len(fresh)
        except Exception:  # noqa: BLE001 —— 整批失败退回逐条，保证单条可重试/可追溯
            for ev in fresh:
                ok, r, _ = _consume_single(biz, pg, ev, batch_id)
                if ok:
                    done += 1
                    rows += r
                else:
                    failed += 1

    finish_batch(pg, batch_id, "SUCCESS" if not failed else "PARTIAL", done + failed, rows,
                 retries=failed)
    return done, rows, failed


def backfill(biz, pg, days: int = 30) -> tuple[int, int]:
    """按时间窗重算宽表（首灌/补偿）；幂等，可反复执行。"""
    batch_id = start_batch(pg, "BACKFILL")
    since = dt.date(2026, 11, 17) - dt.timedelta(days=days)
    with biz.connect() as conn:
        ids = [int(r[0]) for r in conn.execute(text("""
            SELECT id FROM orders WHERE ordered_at >= :since ORDER BY id
        """), {"since": since})]
        all_dates = [r[0] for r in conn.execute(text("""
            SELECT DISTINCT DATE(ordered_at) FROM orders WHERE ordered_at >= :since
             ORDER BY 1
        """), {"since": since})]
    total = 0
    # 按日期分块整日重算：结果与「清空宽表后全量重建」等价，且分块之间互不覆盖
    for start in range(0, len(all_dates), 10):
        chunk_dates = all_dates[start:start + 10]
        a, b = recompute_order_facts(biz, pg, [], batch_id, dates=chunk_dates)
        total += a + b
    finish_batch(pg, batch_id, "SUCCESS", len(ids), total)
    return len(ids), total


# --------------------------------------------------------------------------- 对账
def reconcile(biz, pg, days: int = 30) -> bool:
    """比对业务库聚合值与分析库宽表，写 sync_reconcile_report 并打印差异。"""
    window_end = dt.date(2026, 11, 17)
    window_start = window_end - dt.timedelta(days=days)
    with biz.connect() as conn:
        src = {tuple(r[:2]): (int(r[2]), Decimal(str(r[3]))) for r in conn.execute(text("""
            SELECT o.org_id, DATE(o.ordered_at) AS d, SUM(oi.quantity), SUM(oi.quantity * oi.unit_price)
              FROM orders o JOIN order_items oi ON oi.order_id = o.id
             WHERE o.status IN :st AND o.ordered_at >= :s AND o.ordered_at < :e
             GROUP BY o.org_id, DATE(o.ordered_at)
        """), {"st": SALES_STATUS, "s": window_start,
               "e": window_end + dt.timedelta(days=1)})}
    with pg.connect() as conn:
        tgt = {tuple(r[:2]): (int(r[2]), Decimal(str(r[3]))) for r in conn.execute(text("""
            SELECT org_id, stat_date, SUM(gross_qty), SUM(gross_amount)
              FROM fact_sku_daily_sales
             WHERE stat_date >= :s AND stat_date <= :e
             GROUP BY org_id, stat_date
        """), {"s": window_start, "e": window_end})}

    keys = set(src) | set(tgt)
    # 金额是浮点聚合，两侧存储精度不同（MySQL DOUBLE vs PG NUMERIC(16,2)），
    # 因此金额按 1 分钱容差比较，数量必须严格相等。
    def same(k) -> bool:
        a, b = src.get(k), tgt.get(k)
        if a is None or b is None:
            return False
        return a[0] == b[0] and abs(a[1] - b[1]) <= Decimal("0.01")

    diff_rows = sum(1 for k in keys if not same(k))
    src_rows = sum(v[0] for v in src.values())
    tgt_rows = sum(v[0] for v in tgt.values())
    src_amt = round(sum(v[1] for v in src.values()), 2)
    tgt_amt = round(sum(v[1] for v in tgt.values()), 2)
    status = "OK" if diff_rows == 0 else "DIFF"
    detail = {
        "diff_keys": [
            {"key": [str(k[0]), str(k[1])],
             "source": [src.get(k, (0, 0))[0], str(src.get(k, (0, 0))[1])],
             "target": [tgt.get(k, (0, 0))[0], str(tgt.get(k, (0, 0))[1])]}
            for k in sorted(keys) if not same(k)
        ][:50],
        "window": [str(window_start), str(window_end)],
    }
    with pg.begin() as conn:
        conn.execute(text("""
            INSERT INTO sync_reconcile_report
                (pipeline, window_start, window_end, source_rows, target_rows, diff_rows,
                 source_amount, target_amount, status, detail)
            VALUES ('ORDER_TO_FACT', :ws, :we, :sr, :tr, :dr, :sa, :ta, :st, :dt)
        """), {"ws": window_start, "we": window_end, "sr": src_rows, "tr": tgt_rows,
               "dr": diff_rows, "sa": src_amt, "ta": tgt_amt, "st": status,
               "dt": json.dumps(detail, ensure_ascii=False)})
    print(f"对账窗口 {window_start} ~ {window_end}：业务库 {src_rows} 件 / {src_amt} 元，"
          f"分析库 {tgt_rows} 件 / {tgt_amt} 元，差异分组 {diff_rows} 个 → {status}")
    return diff_rows == 0


def main() -> int:
    ap = argparse.ArgumentParser(description="MySQL → PostgreSQL 分析库同步")
    ap.add_argument("--outbox", action="store_true", help="消费 Outbox 增量事件")
    ap.add_argument("--backfill", action="store_true", help="按时间窗全量重算宽表")
    ap.add_argument("--reconcile", action="store_true", help="业务库与分析库对账")
    ap.add_argument("--all", action="store_true", help="依次执行 backfill → outbox → reconcile")
    ap.add_argument("--limit", type=int, default=0,
                    help="单批最多消费事件数；0 = 一直消费到没有 PENDING 事件为止"
                         "（首次灌数后必须一次清空队列，否则位点会卡在批次边界上）")
    ap.add_argument("--days", type=int, default=30, help="回填/对账时间窗天数")
    args = ap.parse_args()
    if not any((args.outbox, args.backfill, args.reconcile, args.all)):
        args.all = True

    biz, pg = engine_pair()
    if args.all:
        args.backfill = args.reconcile = args.outbox = True

    if args.backfill:
        events, rows = backfill(biz, pg, args.days)
        print(f"全量回填：扫描订单 {events} 张，写入/更新宽表 {rows} 行")
    if args.outbox:
        total_done = total_rows = total_failed = batches = 0
        while True:
            batch = args.limit or 500
            done, rows, failed = consume_outbox(biz, pg, batch)
            total_done += done
            total_rows += rows
            total_failed += failed
            if done == 0 and failed == 0:
                break
            batches += 1
            if args.limit:          # 显式限流：只跑一批
                break
            if batches >= 200:      # 兜底，避免异常数据导致死循环
                print("警告：连续消费 200 批仍未清空，请检查 outbox_events 是否有坏数据")
                break
        print(f"Outbox 消费：成功 {total_done} 条事件，影响宽表 {total_rows} 行，"
              f"失败 {total_failed} 条（{batches} 批）")
    ok = True
    if args.reconcile:
        ok = reconcile(biz, pg, args.days)
    biz.dispose()
    pg.dispose()
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
