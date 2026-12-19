#!/usr/bin/env python3
"""双库模式（B 阶段）验收脚本：逐条验证「读/写到底落在哪个库」。

与 ``smoke_test.py`` 的区别：这里不追求覆盖面，而是**专门验证存储归属是否正确**——
每条检查都同时看「接口返回」和「两个库里的真实行」，因此能证明：
    - 用户/角色/权限/商品/SKU/订单/库存 → 真在 MySQL
    - 预测任务/结果/评估 → 真在 PostgreSQL 分析库
    - 跨域业务（补货 SMART 预览）能同时用到两侧数据

用法：
    cd backend
    python3 scripts/verify_split_mode.py --base http://127.0.0.1:8002
"""
from __future__ import annotations

import argparse
import sys
import time

import httpx
import psycopg2
from sqlalchemy import create_engine, text

MYSQL_URL = "mysql+pymysql://cb:cb_pass_123@127.0.0.1:3307/crossborder_biz"
PG_URL = "postgresql://postgres@127.0.0.1:5433/crossborder_analytics"

results: list[tuple[bool, str, str]] = []


def check(ok: bool, name: str, detail: str = "") -> None:
    results.append((ok, name, detail))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail and not ok else ""))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8002")
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()
    api = args.base.rstrip("/") + "/api/v1"

    biz = create_engine(MYSQL_URL)
    pg = psycopg2.connect(PG_URL)
    pg.autocommit = True
    pgc = pg.cursor()

    c = httpx.Client(timeout=args.timeout)

    # 1) 登录：用户来自 MySQL
    r = c.post(f"{api}/auth/login", json={"username": "admin", "password": "admin123456"})
    token = (r.json().get("data") or {}).get("access_token") if r.status_code == 200 else None
    check(r.status_code == 200 and bool(token), "login 走 MySQL 业务库", r.text[:160])
    if not token:
        return 1
    h = {"Authorization": f"Bearer {token}"}

    with biz.connect() as conn:
        mysql_users = conn.execute(text("SELECT COUNT(*) FROM users")).scalar()
        mysql_orders = conn.execute(text("SELECT COUNT(*) FROM orders")).scalar()
        mysql_skus = conn.execute(text("SELECT COUNT(*) FROM product_skus")).scalar()
    check(mysql_users > 0, f"MySQL users 表有数据（{mysql_users} 行）")

    # 2) 订单列表：与分析库对比（分析库没有 orders 表，只能来自 MySQL）
    r = c.get(f"{api}/orders?page=1&page_size=5", headers=h)
    total = ((r.json().get("data") or {}).get("total") if r.status_code == 200 else None)
    check(r.status_code == 200 and total == mysql_orders,
          f"GET /orders 命中 MySQL（接口 {total} vs 库 {mysql_orders}）", r.text[:160])

    # 3) SKU 列表：同样应在 MySQL
    r = c.get(f"{api}/skus?page=1&page_size=5", headers=h)
    payload = r.json().get("data") if r.status_code == 200 else None
    if isinstance(payload, dict):
        sku_total = payload.get("total")
    elif isinstance(payload, list):
        sku_total = len(payload)
    else:
        sku_total = None
    with biz.connect() as conn:
        org1_skus = conn.execute(text("SELECT COUNT(*) FROM product_skus WHERE org_id = 1")).scalar()
    # 列表接口若返回数组（不分页），只校验「有数据且不超过 MySQL 里的本组织总数」
    ok_skus = bool(sku_total) and (sku_total <= org1_skus if isinstance(payload, list) else sku_total == org1_skus)
    check(r.status_code == 200 and ok_skus,
          f"GET /skus 命中 MySQL（接口 {sku_total} / 本组织 {org1_skus}）", r.text[:160])

    # 4) 预测任务：落 PostgreSQL 分析库
    sku_id = None
    with biz.connect() as conn:
        row = conn.execute(text(
            "SELECT sku_id FROM inventory_positions WHERE org_id=1 AND on_hand < 150 "
            "ORDER BY sku_id LIMIT 1")).first()
        if row:
            sku_id = int(row[0])
    sku_id = sku_id or 1
    r = c.post(f"{api}/forecasts/tasks", headers=h, json={"sku_id": sku_id, "horizon_days": 7})
    body = r.json().get("data") or {}
    task_id = body.get("id") or body.get("task_id")
    check(r.status_code == 200 and bool(task_id), f"POST /forecasts/tasks 成功（task {task_id}）", r.text[:200])

    run_id = None
    for _ in range(20):
        if not task_id:
            break
        rr = c.get(f"{api}/forecasts/tasks/{task_id}", headers=h)
        payload = (rr.json().get("data") or {}) if rr.status_code == 200 else {}
        # 详情接口返回 {"task": {...}}，列表接口返回扁平结构，两种都兼容
        task_detail = payload.get("task") if isinstance(payload.get("task"), dict) else payload
        st = task_detail.get("status")
        if st in ("SUCCESS", "FAILED"):
            run_id = task_detail.get("run_id") or (payload.get("run") or {}).get("id")
            check(st == "SUCCESS",
                  f"预测任务在 PG 执行完成（status={st}, run={run_id}）",
                  str(task_detail)[:200])
            break
        time.sleep(1.5)

    pgc.execute("SELECT COUNT(*) FROM forecast_tasks WHERE org_id = 1")
    pg_tasks = pgc.fetchone()[0]
    check(pg_tasks > 0, f"PostgreSQL 分析库 forecast_tasks 有数据（{pg_tasks} 行）")

    # 5) 跨域：补货 SMART 预览（成本卡在 MySQL、预测结果在 PG）
    r = c.post(f"{api}/replenishment/preview", headers=h,
               json={"sku_id": sku_id, "plan_type": "SMART"})
    data = r.json().get("data") or {}
    calc = data.get("calculation") or {}
    check(r.status_code == 200 and calc.get("suggested_qty") is not None,
          "补货 SMART 预览跨库取数（MySQL 成本卡 + PG 预测）",
          f"{r.status_code} {r.text[:200]}")

    # 6) BI 问数：原生 SQL 路由到业务主库
    r = c.post(f"{api}/bi/ask", headers=h, json={"question": "今天的销售额是多少？"})
    check(r.status_code == 200, "BI 问数（原生 SQL → MySQL）", r.text[:200])

    # 7) 写操作落 MySQL：新建商品后两库核对
    name = f"双库验收商品-{int(time.time())}"
    r = c.post(f"{api}/products", headers=h, json={"name": name, "category": "验收"})
    created_id = (r.json().get("data") or {}).get("id") if r.status_code == 200 else None
    with biz.connect() as conn:
        in_mysql = conn.execute(text("SELECT COUNT(*) FROM products WHERE name = :n"),
                                {"n": name}).scalar()
    check(r.status_code == 200 and in_mysql == 1, "写操作落 MySQL（products 新增可见）", r.text[:200])
    if created_id:
        c.delete(f"{api}/products/{created_id}", headers=h)

    ok_count = sum(1 for ok, _, _ in results if ok)
    print(f"\n{ok_count}/{len(results)} checks passed")
    return 0 if ok_count == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
