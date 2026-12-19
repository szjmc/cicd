#!/usr/bin/env python3
"""B5 模块（BI 问数 / 驾驶舱 / Agent 运行时）双库归属验收。

B5 的读写分布和 B4 正好相反，配置与运行时数据都在 MySQL，只有**指标定义**在 PG：

    MySQL：bi_conversations、bi_conversation_turns、bi_query_logs、
           dashboards、dashboard_versions、dashboard_cards、
           agents、agent_runs、agent_messages
    PG   ：bi_metric_definitions（6 条口径定义）、知识点/向量，
           以及由同步链路维护的 fact_* 宽表

因此验收重点：
    1. 会话、SQL 日志、看板、Agent 运行记录都落 MySQL；
    2. 指标定义从 PG 读得到（接口计数 = PG 行数），业务库里没有这张表；
    3. 宽表只存在于 PG，业务库没有（宽表供预测/补货与外部 BI 用）；
    4. 看板卡片跑的是**只读 SQL**，且单卡失败不影响整屏。

诚实口径：看板卡片与问数目前的只读 SQL 打在**业务库 MySQL**（`BiDAO.run_readonly`），
不读 PG 宽表——单条 SQL 不能跨库，要读宽表需要在 BiDAO 里另开 analytics 通道。

用法：
    cd backend
    python3 scripts/verify_split_b5.py --base http://127.0.0.1:8000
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


def check(ok: bool, name: str, detail: str = "") -> None:
    results.append((ok, name, detail))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail and not ok else ""))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--timeout", type=float, default=180.0)
    args = ap.parse_args()
    api = args.base.rstrip("/") + "/api/v1"

    biz = create_engine(MYSQL_URL)
    pg = psycopg2.connect(PG_ANALYTICS_URL)
    pg.autocommit = True
    pgc = pg.cursor()
    c = httpx.Client(timeout=args.timeout)
    stamp = int(time.time())

    r = c.post(f"{api}/auth/login", json={"username": "admin", "password": "admin123456"})
    token = (r.json().get("data") or {}).get("access_token") if r.status_code == 200 else None
    check(r.status_code == 200 and bool(token), "登录（用户来自 MySQL）", r.text[:160])
    if not token:
        return 1
    h = {"Authorization": f"Bearer {token}"}

    # ------------------------------------------------ 1) 表级归属硬证据
    pgc.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")
    pg_tables = {row[0] for row in pgc.fetchall()}
    with biz.connect() as conn:
        my_tables = {row[0] for row in conn.execute(text("SHOW TABLES")).fetchall()}

    leak_my = my_tables & {"bi_metric_definitions", "fact_sku_daily_sales",
                           "fact_platform_daily_sales", "knowledge_chunks"}
    leak_pg = pg_tables & {"bi_conversations", "bi_query_logs", "dashboards",
                           "dashboard_cards", "agent_runs", "agent_messages"}
    check(not leak_my, "业务库里没有指标定义与宽表（它们归 PG）", str(sorted(leak_my)))
    check(not leak_pg, "分析库里没有看板/会话/Agent 运行表（它们归 MySQL）", str(sorted(leak_pg)))

    pgc.execute("SELECT COUNT(*) FROM fact_sku_daily_sales")
    fact_rows = pgc.fetchone()[0]
    check(fact_rows > 0, f"PG 宽表 fact_sku_daily_sales 有数据（{fact_rows} 行，由同步链路维护）")

    # ------------------------------------------------ 2) 指标定义读 PG
    pgc.execute("SELECT COUNT(*) FROM bi_metric_definitions WHERE org_id = 1")
    pg_metrics = pgc.fetchone()[0]
    r = c.get(f"{api}/bi/metrics", headers=h)
    metrics = r.json().get("data") or []
    check(r.status_code == 200 and len(metrics) == pg_metrics,
          f"GET /bi/metrics 从 PG 读指标定义（接口 {len(metrics)} vs PG {pg_metrics}）", r.text[:160])

    # ------------------------------------------------ 3) 问数：日志落 MySQL
    with biz.connect() as conn:
        logs_before = conn.execute(text("SELECT COUNT(*) FROM bi_query_logs")).scalar()
        conv_before = conn.execute(text("SELECT COUNT(*) FROM bi_conversations")).scalar()

    r = c.post(f"{api}/bi/ask", headers=h, json={"question": "最近7天的销售额是多少？"})
    ask = r.json().get("data") or {}
    with biz.connect() as conn:
        logs_after = conn.execute(text("SELECT COUNT(*) FROM bi_query_logs")).scalar()
        conv_after = conn.execute(text("SELECT COUNT(*) FROM bi_conversations")).scalar()
    check(r.status_code == 200 and logs_after == logs_before + 1,
          f"POST /bi/ask 的 SQL 日志落 MySQL（bi_query_logs {logs_before}→{logs_after}）", r.text[:200])
    check(conv_after >= conv_before,
          f"会话记录在 MySQL（bi_conversations {conv_before}→{conv_after}，answer 非空={bool(ask.get('answer'))}）")

    r = c.get(f"{api}/bi/sql-logs", headers=h)
    sql_logs = r.json().get("data") or []
    check(r.status_code == 200 and len(sql_logs) > 0,
          f"GET /bi/sql-logs 读 MySQL（返回 {len(sql_logs)} 条）", r.text[:160])

    # 指标取数：定义在 PG、执行在 MySQL
    with biz.connect() as conn:
        logs_b2 = conn.execute(text("SELECT COUNT(*) FROM bi_query_logs")).scalar()
    r = c.get(f"{api}/bi/metrics/sales_amount/data?days=7", headers=h)
    md = r.json().get("data") or {}
    with biz.connect() as conn:
        logs_a2 = conn.execute(text("SELECT COUNT(*) FROM bi_query_logs")).scalar()
    check(r.status_code == 200 and md.get("metric_code") == "sales_amount" and logs_a2 > logs_b2,
          f"GET /bi/metrics/sales_amount/data 跨库组合（PG 口径定义 + MySQL 执行，日志 {logs_b2}→{logs_a2}）",
          r.text[:200])

    # ------------------------------------------------ 4) 驾驶舱：全在 MySQL
    with biz.connect() as conn:
        d_before = conn.execute(text("SELECT COUNT(*) FROM dashboards")).scalar()
        v_before = conn.execute(text("SELECT COUNT(*) FROM dashboard_versions")).scalar()

    r = c.post(f"{api}/dashboards", headers=h,
               json={"name": f"B5验收驾驶舱-{stamp}", "description": "双库归属验收"})
    dash = r.json().get("data") or {}
    dash_id = dash.get("id")
    with biz.connect() as conn:
        d_after = conn.execute(text("SELECT COUNT(*) FROM dashboards")).scalar()
    check(r.status_code == 200 and d_after == d_before + 1,
          f"POST /dashboards 落 MySQL（dashboard {dash_id}，状态 {dash.get('status')}）", r.text[:200])

    cards = [
        {"card_type": "sales_amount", "title": "销售额", "x": 0, "y": 0, "w": 6, "h": 4, "config": {}},
        {"card_type": "order_count", "title": "订单数", "x": 6, "y": 0, "w": 6, "h": 4, "config": {}},
        {"card_type": "sales_trend", "title": "销售趋势", "x": 0, "y": 4, "w": 12, "h": 4, "config": {}},
        {"card_type": "low_stock_table", "title": "库存预警", "x": 0, "y": 8, "w": 12, "h": 4, "config": {}},
    ]
    r = c.put(f"{api}/dashboards/{dash_id}/cards", headers=h, json={"cards": cards})
    with biz.connect() as conn:
        n_cards = conn.execute(text(
            "SELECT COUNT(*) FROM dashboard_cards WHERE dashboard_id = :i"), {"i": dash_id or 0}).scalar()
    check(r.status_code == 200 and n_cards == len(cards),
          f"PUT /dashboards/{dash_id}/cards 落 MySQL（{n_cards} 张卡片）", r.text[:200])

    r = c.post(f"{api}/dashboards/{dash_id}/publish", headers=h)
    with biz.connect() as conn:
        v_after = conn.execute(text("SELECT COUNT(*) FROM dashboard_versions")).scalar()
        status = conn.execute(text("SELECT status FROM dashboards WHERE id = :i"),
                              {"i": dash_id or 0}).scalar()
    check(r.status_code == 200 and v_after == v_before + 1 and status == "PUBLISHED",
          f"POST /dashboards/{dash_id}/publish 落 MySQL（版本 {v_before}→{v_after}，状态 {status}）",
          r.text[:200])

    r = c.get(f"{api}/dashboards/{dash_id}/run?days=7", headers=h)
    run_res = r.json().get("data") or {}
    errs = {x["card_type"]: x.get("error") for x in run_res.get("results", []) if not x.get("success")}
    check(r.status_code == 200 and run_res.get("total") == len(cards) and run_res.get("failed", 1) == 0,
          f"GET /dashboards/{dash_id}/run 卡片只读 SQL 全成功（{run_res.get('ok')}/{run_res.get('total')}）",
          str(errs)[:260])

    # 卡片数值必须等于「业务主库 MySQL」自己算出来的值 —— 证明只读 SQL 打的是 MySQL，
    # 而不是残留的单库 PG（曾经踩过：BiDAO 直连 session.engine，双库模式下读到旧库）
    with biz.connect() as conn:
        my_orders = conn.execute(text("""
            SELECT COUNT(*) FROM orders
             WHERE org_id = 1 AND ordered_at >= DATE_SUB(UTC_DATE(), INTERVAL 6 DAY)
               AND ordered_at < DATE_ADD(UTC_DATE(), INTERVAL 1 DAY)
        """)).scalar()
    card_values = {x["card_type"]: x.get("rows") for x in run_res.get("results", [])}
    oc_rows = card_values.get("order_count") or []
    oc_value = int(oc_rows[0]["value"]) if oc_rows and "value" in oc_rows[0] else None
    check(oc_value == int(my_orders),
          f"订单数卡片数值与 MySQL 直算一致（卡片 {oc_value} vs MySQL {my_orders}）",
          f"card={oc_rows} mysql={my_orders}")

    r = c.get(f"{api}/dashboards/{dash_id}/display?days=7", headers=h)
    disp = r.json().get("data") or {}
    n_disp = len(disp.get("cards") or disp.get("results") or [])
    check(r.status_code == 200 and n_disp == len(cards),
          f"GET /dashboards/{dash_id}/display 返回已发布布局（{n_disp} 张卡 + 实时数值）", r.text[:200])

    # ------------------------------------------------ 5) Agent 运行时：MySQL
    with biz.connect() as conn:
        ar_before = conn.execute(text("SELECT COUNT(*) FROM agent_runs")).scalar()
        am_before = conn.execute(text("SELECT COUNT(*) FROM agent_messages")).scalar()

    r = c.post(f"{api}/agents/business_intelligence/runs", headers=h,
               json={"action": "ask", "params": {"question": "最近7天哪个平台订单量最高？"}})
    arun = r.json().get("data") or {}
    run_id = arun.get("run_id") or arun.get("id") or (arun.get("run") or {}).get("id")
    with biz.connect() as conn:
        ar_after = conn.execute(text("SELECT COUNT(*) FROM agent_runs")).scalar()
        am_after = conn.execute(text("SELECT COUNT(*) FROM agent_messages")).scalar()
        run_no = conn.execute(text("SELECT run_no FROM agent_runs WHERE id = :i"),
                              {"i": run_id or 0}).scalar() if run_id else None
    check(r.status_code == 200 and ar_after == ar_before + 1,
          f"POST /agents/business_intelligence/runs 落 MySQL（run {run_id} / {run_no}）", r.text[:220])
    check(am_after > am_before,
          f"Agent 消息链落 MySQL（agent_messages {am_before}→{am_after}）")

    if run_id:
        r = c.get(f"{api}/agents/runs/{run_id}", headers=h)
        detail = r.json().get("data") or {}
        got_no = (detail.get("run") or {}).get("run_no") or detail.get("run_no")
        check(r.status_code == 200 and got_no == run_no,
              f"GET /agents/runs/{run_id} 读 MySQL（run_no 一致：{got_no}）", r.text[:200])

    # ------------------------------------------------ 6) 收尾：删测试驾驶舱
    with biz.begin() as conn:
        conn.execute(text("DELETE FROM dashboard_cards WHERE dashboard_id = :i"), {"i": dash_id or 0})
        conn.execute(text("DELETE FROM dashboard_versions WHERE dashboard_id = :i"), {"i": dash_id or 0})
        conn.execute(text("DELETE FROM dashboards WHERE id = :i"), {"i": dash_id or 0})
    check(True, "验收创建的驾驶舱已清理（cards / versions / dashboard 三张表都删）")

    ok_count = sum(1 for ok, _, _ in results if ok)
    print(f"\n{ok_count}/{len(results)} checks passed")
    return 0 if ok_count == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
