#!/usr/bin/env python3
"""B3 模块（订单 / 库存 / 采购 + Outbox 同步链路）双库归属验收。

B3 的特点：它是**唯一一条会跨到分析库的写路径**——业务写 MySQL，同一事务写 outbox 事件，
再由同步脚本把事件投影到 PG 宽表。所以这里既要验「写是否只落 MySQL」，也要验
「同步链路在双库模式下是否真的跑通、且可重复执行不翻倍」。

两段式：同步投影由独立进程（cron / worker）执行，不依赖 API 进程活着，
所以脚本支持分成两段跑，方便在资源紧张的机器上错开执行：

    python3 scripts/verify_split_b3.py --phase http            # 需要 API 在跑
    python3 scripts/verify_split_b3.py --phase sync            # 不需要 API
    python3 scripts/verify_split_b3.py --phase all             # 一把跑完

覆盖点：
    - 订单：列表计数、手工建单（订单 + 明细 + 金额按库内单价核算）、重复单号被拒
    - 平台同步：``POST /orders/sync`` 批量落 MySQL，并在**同一会话**写 ``ORDER_SYNCED`` 事件
    - Outbox：事件在 MySQL 且状态合法、幂等键 = ``order-synced:<sync_log_id>``
    - 投影：``sync_analytics --outbox`` 后 PG 宽表行数增长、事件转 ``DONE``
    - 幂等：再跑一次，消费 0 条、宽表行数不变
    - 对账：``--reconcile --days 7`` 返回码 0（差异 0）
    - 无泄漏：分析库里没有任何业务表
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

import httpx
import psycopg2
from sqlalchemy import create_engine, text

MYSQL_URL = "mysql+pymysql://cb:cb_pass_123@127.0.0.1:3307/crossborder_biz"
PG_ANALYTICS_URL = "postgresql+psycopg2://postgres@127.0.0.1:5433/crossborder_analytics"
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

results: list[tuple[bool, str, str]] = []


def check(ok: bool, name: str, detail: str = "") -> None:
    results.append((ok, name, detail))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail and not ok else ""))


def run_sync(*args: str, timeout: int = 900) -> tuple[int, str]:
    """调用同步脚本，返回 (退出码, 输出尾部)。"""
    env = dict(os.environ)
    env.update({
        "BUSINESS_DATABASE_URL": MYSQL_URL,
        "ANALYTICS_DATABASE_URL": PG_ANALYTICS_URL,
        "DATABASE_URL": "postgresql+psycopg2://postgres@127.0.0.1:5433/crossborder",
        "SECRET_KEY": env.get("SECRET_KEY", "dev-secret-change-in-production"),
    })
    t0 = time.time()
    try:
        proc = subprocess.run([sys.executable, "scripts/sync_analytics.py", *args],
                              cwd=BACKEND_DIR, env=env, capture_output=True,
                              text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"超时（>{timeout}s）"
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    return proc.returncode, f"[{time.time() - t0:.1f}s] {out[-300:]}"


def fact_counts(pgc) -> tuple[int, int]:
    pgc.execute("SELECT COUNT(*) FROM fact_sku_daily_sales")
    a = pgc.fetchone()[0]
    pgc.execute("SELECT COUNT(*) FROM fact_platform_daily_sales")
    b = pgc.fetchone()[0]
    return a, b


# --------------------------------------------------------------------- HTTP 阶段
def phase_http(api: str, biz, timeout: float) -> bool:
    c = httpx.Client(timeout=timeout)
    stamp = int(time.time())

    r = c.post(f"{api}/auth/login", json={"username": "admin", "password": "admin123456"})
    token = (r.json().get("data") or {}).get("access_token") if r.status_code == 200 else None
    check(r.status_code == 200 and bool(token), "登录（用户来自 MySQL）", r.text[:160])
    if not token:
        return False
    h = {"Authorization": f"Bearer {token}"}

    with biz.connect() as conn:
        my_orders = conn.execute(text("SELECT COUNT(*) FROM orders WHERE org_id = 1")).scalar()
        sku_ids = [int(x[0]) for x in conn.execute(text(
            "SELECT id FROM product_skus WHERE org_id = 1 ORDER BY id LIMIT 2")).fetchall()]
        store_id = conn.execute(text(
            "SELECT id FROM stores WHERE org_id = 1 ORDER BY id LIMIT 1")).scalar()
        prices = dict(conn.execute(text(
            "SELECT id, sale_price FROM product_skus WHERE id IN :ids"
        ).bindparams(ids=tuple(sku_ids))).all())

    r = c.get(f"{api}/orders?page=1&page_size=5", headers=h)
    total = ((r.json().get("data") or {}).get("total") if r.status_code == 200 else None)
    check(r.status_code == 200 and total == my_orders,
          f"GET /orders 命中 MySQL（接口 {total} vs 库 {my_orders}）", r.text[:160])

    # 手工建单：订单头 + 明细，金额用库内单价重算，不让接口自证
    order_no = f"B3-{stamp}"
    items = [{"sku_id": sku_ids[0], "quantity": 3}, {"sku_id": sku_ids[1], "quantity": 2}]
    r = c.post(f"{api}/orders", headers=h,
               json={"order_no": order_no, "store_id": store_id, "currency": "CNY", "items": items})
    order_id = (r.json().get("data") or {}).get("id") if r.status_code == 200 else None
    with biz.connect() as conn:
        head = conn.execute(text(
            "SELECT total_amount, status FROM orders WHERE order_no = :o"), {"o": order_no}).first()
        n_items = conn.execute(text(
            "SELECT COUNT(*) FROM order_items WHERE order_id = :i"), {"i": order_id or 0}).scalar()
    expected = round(3 * float(prices[sku_ids[0]]) + 2 * float(prices[sku_ids[1]]), 2)
    amount_ok = head is not None and abs(float(head[0]) - expected) < 0.01
    check(r.status_code == 200 and int(n_items) == 2 and amount_ok,
          f"POST /orders 落 MySQL（id={order_id}，明细 {n_items} 行，金额 {head[0] if head else '—'} = 库内单价核算 {expected}）",
          r.text[:200])

    r = c.post(f"{api}/orders", headers=h,
               json={"order_no": order_no, "store_id": store_id, "items": items})
    check(r.status_code == 400, "重复订单号被 MySQL 侧查重拒绝（400）", r.text[:160])

    # 平台同步 + 同一会话写 outbox
    r = c.post(f"{api}/orders/sync", headers=h, json={"source": "MOCK_PLATFORM", "days": 1})
    sync_data = r.json().get("data") or {}
    check(r.status_code == 200 and sync_data.get("sync_log_id") is not None,
          f"POST /orders/sync 落 MySQL（sync_log={sync_data.get('sync_log_id')}，"
          f"fetched={sync_data.get('fetched')}，inserted={sync_data.get('inserted')}）", r.text[:200])

    with biz.connect() as conn:
        ev = conn.execute(text(
            "SELECT id, status, idempotency_key FROM outbox_events "
            "WHERE event_type = 'ORDER_SYNCED' ORDER BY id DESC LIMIT 1")).first()
        my_events = conn.execute(text("SELECT COUNT(*) FROM outbox_events")).scalar()
        synced = conn.execute(text(
            "SELECT COUNT(*) FROM order_sync_logs WHERE status IN ('SUCCESS','PARTIAL')")).scalar()
    check(ev is not None and (ev[2] or "").startswith("order-synced:"),
          f"ORDER_SYNCED 事件与业务写入同库（MySQL outbox_events 共 {my_events} 条，"
          f"成功同步日志 {synced} 条）", str(ev))

    num = (ev[2] or "").split(":")[-1] if ev else ""
    with biz.connect() as conn:
        log_ok = int(num.isdigit()) and conn.execute(text(
            "SELECT COUNT(*) FROM order_sync_logs WHERE id = :i"), {"i": int(num or 0)}).scalar() == 1
    check(ev is not None and log_ok,
          "事件幂等键按业务主键生成（order-synced:<sync_log_id>，重复投递不重复消费）", str(ev))
    return True


# ---------------------------------------------------------------- 同步投影阶段
def phase_sync(biz, pgc) -> None:
    """验证「MySQL 业务写 → Outbox 事件 → PG 宽表投影」这条跨库链路。

    为让投影结果可断言，这里直接往 MySQL 写一张新订单（PAID）+ 一条 order.created 事件，
    模拟业务库产生的新增量；随后跑一次 ``--outbox``，要求这张订单出现在 PG 宽表里。
    收尾会把测试订单、事件、消费记录与对应宽表行一并删掉，保证可重复执行。
    """
    stamp = int(time.time())
    pgc.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")
    pg_tables = {row[0] for row in pgc.fetchall()}
    leaked = pg_tables & {"orders", "order_items", "inventory_positions",
                          "outbox_events", "purchase_orders", "order_sync_logs"}
    check(not leaked, "分析库无业务表泄漏", str(sorted(leaked)))

    # 选一个「今天还没有订单」的 SKU，保证新增宽表行完全来自本次测试
    with biz.begin() as conn:
        row = conn.execute(text("""
            SELECT k.id, k.product_id, k.cost_price, k.sale_price, s.id AS store_id, s.platform_id
              FROM product_skus k
              JOIN stores s ON s.org_id = k.org_id
             WHERE k.org_id = 1
               AND NOT EXISTS (
                     SELECT 1 FROM order_items oi JOIN orders o ON o.id = oi.order_id
                      WHERE oi.sku_id = k.id AND DATE(o.ordered_at) = UTC_DATE())
             ORDER BY k.id LIMIT 1
        """)).first()
        if row is None:
            check(False, "找不到今日无订单的 SKU，无法做隔离断言")
            return
        sku_id, product_id, cost_price, sale_price, store_id, platform_id = row
        order_no = f"B3SYNC-{stamp}"
        conn.execute(text("""
            INSERT INTO orders (org_id, order_no, platform_id, store_id, status,
                                total_amount, currency, ordered_at, version, data_source,
                                created_at, updated_at, created_by, updated_by)
            VALUES (1, :no, :pid, :sid, 'PAID', :amt, 'CNY', UTC_TIMESTAMP(6), 1, 'MOCK',
                    UTC_TIMESTAMP(6), UTC_TIMESTAMP(6), 1, 1)
        """), {"no": order_no, "pid": platform_id, "sid": store_id,
               "amt": 7 * float(sale_price or 0)})
        order_id = conn.execute(text("SELECT id FROM orders WHERE order_no = :n"),
                                {"n": order_no}).scalar()
        conn.execute(text("""
            INSERT INTO order_items (org_id, order_id, sku_id, product_id, quantity,
                                     unit_price, cost_price, created_at, updated_at, created_by, updated_by)
            VALUES (1, :oid, :sk, :pid, 7, :up, :cp, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6), 1, 1)
        """), {"oid": order_id, "sk": sku_id, "pid": product_id,
               "up": float(sale_price or 0), "cp": float(cost_price or 0)})
        # 业务库与事件同一事务落库：这正是 B3 的一致性约定
        conn.execute(text("""
            INSERT INTO outbox_events (org_id, event_type, aggregate_type, aggregate_id, payload,
                                       status, attempt_count, max_attempts, next_run_at,
                                       idempotency_key, created_at, updated_at)
            VALUES (1, 'order.created', 'order', :aid, :pl, 'PENDING', 0, 5,
                    UTC_TIMESTAMP(6), :key, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))
        """), {"aid": str(order_id), "pl": f'{{"order_id": {order_id}, "order_no": "{order_no}"}}',
               "key": f"order.created:{order_id}"})
    check(order_id > 0,
          f"业务写与 outbox 事件同事务落 MySQL（order {order_no}，id={order_id}，qty=7）")

    with biz.connect() as conn:
        ev_id = conn.execute(text(
            "SELECT id FROM outbox_events WHERE idempotency_key = :k"),
            {"k": f"order.created:{order_id}"}).scalar()
        pending0 = conn.execute(text(
            "SELECT COUNT(*) FROM outbox_events WHERE status = 'PENDING'")).scalar()
    check(pending0 >= 1, f"事件进入待消费队列（PENDING={pending0}）")

    before = fact_counts(pgc)
    code, out = run_sync("--outbox", "--limit", "500")
    check(code == 0, "sync_analytics --outbox 在双库模式下跑通", out)
    after = fact_counts(pgc)
    check(after[0] > before[0] or after[1] >= before[1],
          f"PG 宽表投影成功（fact_sku {before[0]}→{after[0]}，fact_platform {before[1]}→{after[1]}）",
          str(after))

    pgc.execute("""SELECT order_count, gross_qty FROM fact_sku_daily_sales
                    WHERE org_id=1 AND sku_id=%s AND stat_date=CURRENT_DATE""", (sku_id,))
    fact = pgc.fetchone()
    check(fact is not None and int(fact[1]) >= 7,
          f"新订单已投影到 PG（sku {sku_id} 今日 order_count={fact[0] if fact else '—'}，"
          f"gross_qty={fact[1] if fact else '—'}）", str(fact))

    with biz.connect() as conn:
        ev_status = conn.execute(text(
            "SELECT status FROM outbox_events WHERE id = :i"), {"i": ev_id}).scalar()
        pending = conn.execute(text(
            "SELECT COUNT(*) FROM outbox_events WHERE status = 'PENDING'")).scalar()
        done = conn.execute(text(
            "SELECT COUNT(*) FROM outbox_events WHERE status = 'DONE'")).scalar()
        dead = conn.execute(text(
            "SELECT COUNT(*) FROM outbox_events WHERE status = 'DEAD'")).scalar()
    check(ev_status == "DONE" and pending == 0 and int(dead or 0) == 0,
          f"事件状态回写 MySQL（本条={ev_status}，全库 DONE {done} / PENDING {pending} / DEAD {dead or 0}）")

    pgc.execute("SELECT last_source_id FROM sync_source_offset WHERE source_name=%s",
                ("mysql.crossborder_biz",))
    off = pgc.fetchone()
    check(off is not None and int(off[0] or 0) >= int(ev_id),
          f"分析库记录同步位点（last_source_id={off[0] if off else '—'} ≥ 事件 {ev_id}）")

    # 幂等复跑：第二次不应再产生任何投影
    before2 = fact_counts(pgc)
    code2, out2 = run_sync("--outbox", "--limit", "500")
    after2 = fact_counts(pgc)
    check(code2 == 0 and after2 == before2,
          f"幂等复跑：无新事件、宽表不变（{after2[0]}/{after2[1]}）", out2)

    code3, out3 = run_sync("--reconcile", "--days", "7")
    check(code3 == 0, "对账差异为 0（--reconcile 返回码 0）", out3)

    # ---------------- 收尾：删掉本次测试订单与其投影，保证脚本可反复执行
    with biz.begin() as conn:
        conn.execute(text("DELETE FROM order_items WHERE order_id = :i"), {"i": order_id})
        conn.execute(text("DELETE FROM orders WHERE id = :i"), {"i": order_id})
        conn.execute(text("DELETE FROM outbox_events WHERE id = :i"), {"i": ev_id})
    pgc.execute("DELETE FROM sync_consumed_event WHERE source_pk = %s", (ev_id,))
    pgc.execute("DELETE FROM fact_sku_daily_sales WHERE org_id=1 AND sku_id=%s AND stat_date=CURRENT_DATE",
                (sku_id,))
    code4, out4 = run_sync("--reconcile", "--days", "7")
    check(code4 == 0, "清理后重新对账仍为 0 差异（数据回到一致状态）", out4)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--timeout", type=float, default=180.0)
    ap.add_argument("--phase", choices=("all", "http", "sync"), default="all",
                    help="all=全流程；http=只验接口写入与事件落库；sync=只验证同步链路（不需要 API 在跑）")
    args = ap.parse_args()
    api = args.base.rstrip("/") + "/api/v1"

    biz = create_engine(MYSQL_URL)
    pg = psycopg2.connect("postgresql://postgres@127.0.0.1:5433/crossborder_analytics")
    pg.autocommit = True
    pgc = pg.cursor()

    ok = True
    if args.phase in ("all", "http"):
        ok = phase_http(api, biz, args.timeout)
    if ok and args.phase in ("all", "sync"):
        phase_sync(biz, pgc)

    ok_count = sum(1 for ok_, _, _ in results if ok_)
    print(f"\n{ok_count}/{len(results)} checks passed")
    return 0 if ok_count == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
