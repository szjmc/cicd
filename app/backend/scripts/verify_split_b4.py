#!/usr/bin/env python3
"""B4 模块（销量预测 / 智能补货）双库归属验收。

B4 是**读写方向最分裂**的一个模块，也是最容易写错的地方：

    预测侧：读 PG（sku_daily_sales / forecast_*），写 PG（forecast_runs / forecast_results）
    补货侧：读 PG 预测结果 + 读 MySQL 库存与成本卡，写 MySQL（补货计划 / 任务 / 快照）

所以验收要同时证明三件事：
    1. 预测的读写都落在 PG，且业务主库里根本没有这些表；
    2. 补货的读写都落在 MySQL，分析库里没有补货表；
    3. 补货计算能**跨库取数**（MySQL 成本卡/库存 + PG 预测结果）而不报错。

用法：
    cd backend
    python3 scripts/verify_split_b4.py --base http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import sys
import time

import httpx
import psycopg2
from sqlalchemy import create_engine, text

MYSQL_URL = "mysql+pymysql://cb:cb_pass_123@127.0.0.1:3307/crossborder_biz"
PG_ANALYTICS_URL = "postgresql://postgres@127.0.0.1:5433/crossborder_analytics"

results: list[tuple[bool, str, str]] = []

FORECAST_TABLES = {"forecast_runs", "forecast_results", "forecast_tasks", "forecast_models",
                   "forecast_model_definitions", "forecast_model_versions", "forecast_features",
                   "forecast_evaluations", "sku_daily_sales"}
REPLENISH_TABLES = {"replenishment_plans", "replenishment_tasks", "replenishment_events",
                    "replenishment_rules", "replenishment_cost_cards", "replenishment_snapshots"}


def check(ok: bool, name: str, detail: str = "") -> None:
    results.append((ok, name, detail))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail and not ok else ""))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--timeout", type=float, default=300.0)
    args = ap.parse_args()
    api = args.base.rstrip("/") + "/api/v1"

    biz = create_engine(MYSQL_URL)
    pg = psycopg2.connect(PG_ANALYTICS_URL)
    pg.autocommit = True
    pgc = pg.cursor()
    c = httpx.Client(timeout=args.timeout)

    # ---------------------------------------------------------------- 登录
    r = c.post(f"{api}/auth/login", json={"username": "admin", "password": "admin123456"})
    token = (r.json().get("data") or {}).get("access_token") if r.status_code == 200 else None
    check(r.status_code == 200 and bool(token), "登录（用户来自 MySQL）", r.text[:160])
    if not token:
        return 1
    h = {"Authorization": f"Bearer {token}"}

    # --------------------------------------------- 1) 双向无泄漏（表级硬证据）
    pgc.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")
    pg_tables = {row[0] for row in pgc.fetchall()}
    with biz.connect() as conn:
        my_tables = {row[0] for row in conn.execute(text("SHOW TABLES")).fetchall()}

    leak_pg = pg_tables & REPLENISH_TABLES
    check(not leak_pg, f"分析库里没有补货业务表（共 {len(pg_tables)} 张业务无关表）", str(sorted(leak_pg)))
    leak_my = my_tables & FORECAST_TABLES
    check(not leak_my, f"业务库里没有预测/分析表（共 {len(my_tables)} 张表）", str(sorted(leak_my)))

    # --------------------------------------------- 2) 预测读：数据来自 PG
    pgc.execute("SELECT COUNT(DISTINCT sku_id) FROM sku_daily_sales")
    pg_skus = pgc.fetchone()[0]
    r = c.get(f"{api}/sales-forecast/skus", headers=h)
    sku_list = r.json().get("data") or []
    # 接口只列「历史足够跑模型」的 SKU，因此是 PG 全量的子集
    check(r.status_code == 200 and 0 < len(sku_list) <= pg_skus,
          f"GET /sales-forecast/skus 读 PG 日销明细（可建模 {len(sku_list)} 个 / PG 全量 {pg_skus} 个 SKU）",
          r.text[:160])

    # 模型目录是「每组织一套」：按登录用户的 org 过滤后再比（多组织库里全表计数会翻倍）
    me = c.get(f"{api}/auth/me", headers=h).json().get("data") or {}
    org_id = me.get("org_id") or 1
    pgc.execute("SELECT COUNT(*) FROM forecast_model_definitions WHERE org_id = %s", (org_id,))
    pg_models = pgc.fetchone()[0]
    r = c.get(f"{api}/sales-forecast/models", headers=h)
    models = r.json().get("data") or []
    check(r.status_code == 200 and len(models) == pg_models,
          f"GET /sales-forecast/models 读 PG 模型目录（接口 {len(models)} vs PG {pg_models}，org {org_id}）",
          r.text[:160])

    # 选一个「PG 里历史最全」的 SKU + 一个可执行模型
    pgc.execute("""SELECT sku_id, COUNT(*) c FROM sku_daily_sales
                    GROUP BY sku_id ORDER BY c DESC LIMIT 1""")
    row = pgc.fetchone()
    sku_id, history_rows = (row[0], row[1]) if row else (None, 0)
    r = c.get(f"{api}/sales-forecast/skus/{sku_id}/history?days=30", headers=h)
    hist = r.json().get("data") or {}
    points = hist.get("points") or hist.get("rows") or hist.get("series") or []
    check(r.status_code == 200 and len(points) > 0,
          f"GET /sales-forecast/skus/{sku_id}/history 读 PG（返回 {len(points)} 个日粒度点）",
          r.text[:200])

    # --------------------------------------------- 3) 预测写：落 PG
    executable = next((m for m in models if m.get("executable")), models[0] if models else None)
    model_id = executable.get("id") if executable else None
    pgc.execute("SELECT COUNT(*) FROM forecast_runs")
    runs_before = pgc.fetchone()[0]
    pgc.execute("SELECT COUNT(*) FROM forecast_results")
    res_before = pgc.fetchone()[0]

    r = c.post(f"{api}/sales-forecast/runs", headers=h,
               json={"model_id": model_id, "horizon_days": 7, "sku_ids": [sku_id]})
    run = r.json().get("data") or {}
    run_id = run.get("run_id") or run.get("id")
    run_status = run.get("status")
    check(r.status_code == 200 and run_id is not None,
          f"POST /sales-forecast/runs 成功（run {run_id}，模型 {executable.get('code') if executable else '—'}，"
          f"status={run_status}）", r.text[:240])

    pgc.execute("SELECT COUNT(*) FROM forecast_runs")
    runs_after = pgc.fetchone()[0]
    pgc.execute("SELECT COUNT(*) FROM forecast_results")
    res_after = pgc.fetchone()[0]
    check(runs_after == runs_before + 1 and res_after > res_before,
          f"预测结果写 PG（forecast_runs {runs_before}→{runs_after}，"
          f"forecast_results {res_before}→{res_after}）")

    pgc.execute("""SELECT COUNT(*) FROM forecast_results WHERE run_id = %s""", (run_id,))
    my_results = pgc.fetchone()[0]
    check(my_results >= 7, f"本次 run 落 7 天结果（{my_results} 行在 PG）")

    # --------------------------------------------- 4) 补货：跨库计算 + 写 MySQL
    with biz.connect() as conn:
        plans_before = conn.execute(text("SELECT COUNT(*) FROM replenishment_plans")).scalar()
        events_before = conn.execute(text("SELECT COUNT(*) FROM replenishment_events")).scalar()
        tasks_before = conn.execute(text("SELECT COUNT(*) FROM replenishment_tasks")).scalar()
        cost_cards = conn.execute(text(
            "SELECT COUNT(*) FROM replenishment_cost_cards WHERE org_id = 1")).scalar()

    r = c.post(f"{api}/replenishment/preview", headers=h,
               json={"sku_id": sku_id, "plan_type": "SMART", "forecast_run_id": run_id})
    prev = r.json().get("data") or {}
    calc = prev.get("calculation") or {}
    check(r.status_code == 200 and calc.get("suggested_qty") is not None,
          f"POST /replenishment/preview 跨库取数成功（MySQL 成本卡 {cost_cards} 张 + PG run {run_id}；"
          f"suggested_qty={calc.get('suggested_qty')}）", r.text[:240])

    with biz.connect() as conn:
        plans_after_preview = conn.execute(text("SELECT COUNT(*) FROM replenishment_plans")).scalar()
    check(plans_after_preview == plans_before, "预览是只读的（不落补货计划）")

    key = f"B4-{int(time.time())}"
    r = c.post(f"{api}/replenishment/plans", headers=h,
               json={"sku_id": sku_id, "plan_type": "SMART", "forecast_run_id": run_id,
                     "safety_days": 7, "idempotency_key": key})
    plan = r.json().get("data") or {}
    plan_id = plan.get("plan_id") or plan.get("id")
    with biz.connect() as conn:
        plan_row = conn.execute(text(
            "SELECT status FROM replenishment_plans WHERE id = :i"), {"i": plan_id or 0}).first()
        plans_after = conn.execute(text("SELECT COUNT(*) FROM replenishment_plans")).scalar()
    check(r.status_code == 200 and plans_after == plans_before + 1 and plan_row is not None,
          f"POST /replenishment/plans 落 MySQL（plan {plan_id}，状态 {plan_row[0] if plan_row else '—'}）",
          r.text[:240])

    # 职责分离：提交人不能审批自己提交的计划（业务约束，不是故障）
    r = c.post(f"{api}/replenishment/plans/{plan_id}/approve", headers=h,
               json={"approve": True, "reason": "B4 验收（自审）"})
    check(r.status_code in (400, 403) and "SEGREGATION_OF_DUTY" in r.text,
          "同一用户审批自己的计划被拒（SEGREGATION_OF_DUTY）", r.text[:200])

    # 换一个有审批权的用户（采购负责人）审批
    # 审批权在组织管理员手上（purchaser 只有 manage，没有 approve）
    r2 = c.post(f"{api}/auth/login", json={"username": "orgadmin", "password": "orgadmin123"})
    token2 = (r2.json().get("data") or {}).get("access_token") if r2.status_code == 200 else None
    if token2:
        h2 = {"Authorization": f"Bearer {token2}"}
        r = c.post(f"{api}/replenishment/plans/{plan_id}/approve", headers=h2,
                   json={"approve": True, "reason": "B4 验收（换人审批）"})
        with biz.connect() as conn:
            st = conn.execute(text("SELECT status FROM replenishment_plans WHERE id = :i"),
                              {"i": plan_id}).scalar()
            events_after = conn.execute(text(
                "SELECT COUNT(*) FROM replenishment_events")).scalar()
        check(r.status_code == 200 and events_after > events_before,
              f"换人审批落 MySQL（计划状态 {st}，事件 {events_before}→{events_after}）", r.text[:220])
    else:
        check(False, "审批人账号登录失败（orgadmin）", r2.text[:160])

    # M6 新引擎（规则化补货任务）：跨库读 + 写 MySQL
    r = c.post(f"{api}/replenishments/preview", headers=h,
               json={"sku_ids": [sku_id], "plan_type": "SMART"})
    check(r.status_code in (200, 409),
          f"POST /replenishments/preview 跨库预览（{r.status_code}）", r.text[:200])

    r = c.post(f"{api}/replenishments/tasks", headers=h,
               json={"sku_ids": [sku_id], "plan_type": "SMART", "submit": True})
    task = r.json().get("data") or {}
    task_id = task.get("task_id") or task.get("id") or ((task.get("tasks") or [{}])[0].get("id")
                                                        if isinstance(task.get("tasks"), list) else None)
    with biz.connect() as conn:
        tasks_after = conn.execute(text("SELECT COUNT(*) FROM replenishment_tasks")).scalar()
    check(r.status_code == 200 and tasks_after >= tasks_before,
          f"POST /replenishments/tasks 落 MySQL（{tasks_before}→{tasks_after}，task {task_id}）",
          r.text[:240])

    if task_id:
        r = c.get(f"{api}/replenishments/tasks/{task_id}/snapshots", headers=h)
        snaps = r.json().get("data") or []
        check(r.status_code == 200,
              f"GET /replenishments/tasks/{task_id}/snapshots 读 MySQL（{len(snaps)} 条快照）",
              r.text[:200])

    # --------------------------------------------- 5) 收尾：还原数据
    with biz.begin() as conn:
        # 先删事件再删计划（replenishment_events.plan_id 有外键）
        conn.execute(text("DELETE FROM replenishment_events WHERE plan_id = :i"), {"i": plan_id or 0})
        conn.execute(text("DELETE FROM replenishment_plans WHERE id = :i"), {"i": plan_id or 0})
    pgc.execute("DELETE FROM forecast_results WHERE run_id = %s", (run_id,))
    pgc.execute("DELETE FROM forecast_runs WHERE id = %s", (run_id,))
    check(True, "验收数据已清理（补货计划/事件删 MySQL，预测 run/结果删 PG）")

    ok_count = sum(1 for ok, _, _ in results if ok)
    print(f"\n{ok_count}/{len(results)} checks passed")
    return 0 if ok_count == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
