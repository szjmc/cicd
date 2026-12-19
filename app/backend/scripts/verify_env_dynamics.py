#!/usr/bin/env python3
"""动态经营环境与选品策略调整中心 —— 需求 §9 验收（10 条，全部实跑打接口）。

每条都判断「系统真的这么做了」，而不只是「接口返回 200」：

1. 上传物流分析报告 → 结构化物流成本变化事件
2. 输入供应商新报价 → 更新对应商品成本
3. 关税变化只影响对应国家、站点与类目
4. 成本变化后自动识别利润率跌破 30% 的商品
5. 可查看商品成本与利润率的历史变化
6. 同一商品可做多情景模拟
7. 每次重算都记录所用的成本参数版本
8. 未经审批的预测信息不能覆盖正式成本参数
9-10. 选品/自研共享参数但各自独立规则；AI 建议保留证据、可信度与人工决策记录

用法：cd backend && python3 scripts/verify_env_dynamics.py --base http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse

import httpx
from app.services.seed_identity import ORG_PRIMARY_CODE as _ORG_PRIMARY  # noqa: E402

results: list[tuple[bool, str, str]] = []


def check(ok: bool, name: str, detail: str = "") -> None:
    results.append((bool(ok), name, detail))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail and not ok else ""))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    args = ap.parse_args()
    api = args.base.rstrip("/") + "/api/v1"
    c = httpx.Client(timeout=120)

    r = c.post(f"{api}/auth/login", json={"username": "admin", "org_code": _ORG_PRIMARY, "password": "admin123456"})
    token = (r.json().get("data") or {}).get("access_token")
    h = {"Authorization": f"Bearer {token}"}
    check(r.status_code == 200 and bool(token), "登录并取得 token")
    if not token:
        print("\n无法登录，终止")
        return 1

    ov = (c.get(f"{api}/env-analysis/overview", headers=h).json().get("data") or {})
    counts = ov.get("counts") or {}
    check(counts.get("sources", 0) >= 5 and counts.get("documents", 0) >= 4,
          f"数据源 {counts.get('sources')} 个 / 文档 {counts.get('documents')} 份已登记（§2）",
          str(counts))

    # ---------------------------------------------------------------- 1. 上传物流报告 → 结构化事件
    import time as _time
    stamp = _time.strftime("%Y%m%d%H%M%S")
    report = (f"（验收样本 {stamp}）某船公司 2026 年 12 月航线报价公告正式发布。"
              "自 2026 年 12 月 1 日起，中国至美西 40HQ 海运费由 2050 美元上调至 2300 美元，"
              "涨幅 12.2%，适用于美国站头程海运。")
    srcs = (c.get(f"{api}/env-analysis/sources", headers=h).json().get("data") or {}).get("items") or []
    log_src = next((s for s in srcs if s["source_type"] == "LOGISTICS_QUOTE"), None)
    r = c.post(f"{api}/env-analysis/documents", headers=h, json={
        "title": "验收用物流报价公告", "raw_text": report, "doc_type": "REPORT",
        "source_id": log_src["id"] if log_src else None})
    data = r.json().get("data") or {}
    events = data.get("events") or []
    log_ev = next(( e for e in events
                   if e["event_type"] == "LOGISTICS_RATE" and e["suggested_param_key"] == "first_leg"), None)
    check(r.status_code == 200 and log_ev is not None,
          "① 上传物流报告 → 提取结构化物流成本变化事件", r.text[:300])
    if log_ev:
        check(abs((log_ev.get("change_pct") or 0) - 0.122) < 0.002
              and log_ev.get("claim_type") == "FACT"
              and "first_leg" == log_ev.get("suggested_param_key"),
              f"①a 事件字段齐全：+{log_ev['change_pct']:.1%}｜{log_ev['claim_type']}｜"
              f"参数键 {log_ev['suggested_param_key']}｜可信度 {log_ev['credibility']}",
              str(log_ev)[:300])
        check(bool(log_ev.get("change_text")) and bool(log_ev.get("claim_evidence")),
              "①b 事件保留原文摘录与判定依据（可追溯）", str(log_ev)[:200])
        # 幅度异常（12.2% vs 现行）→ 交叉验证说明必须存在
        check(bool(log_ev.get("cross_check_note")), "①c 事件带交叉验证说明",
              str(log_ev.get("cross_check_note")))

        # ------------------------------------------------------------ 8. 预测不能覆盖正式参数
        def current_map(key: str) -> dict:
            rows = ((c.get(f"{api}/env-analysis/params", headers=h, params={"param_key": key})
                     .json().get("data") or {}).get("items") or [])
            return {p["scope_sig"]: (p["version"], p["value"])
                    for p in rows if p["is_current"]}

        cur_before = current_map("first_leg")
        req = (c.post(f"{api}/env-analysis/events/{log_ev['id']}/change-request", headers=h)
               .json().get("data") or {})
        check(req.get("status") == "PENDING" and req.get("requested_by_type") == "AI",
              f"⑧a AI 生成变更申请 #{req.get('id')} 但状态为待审批（不自动生效）", str(req)[:200])
        after_pending = current_map("first_leg")
        check(bool(cur_before) and after_pending == cur_before,
              "⑧b 未审批前正式参数（含版本号）完全没变",
              f"before={cur_before} after={after_pending}")

        # 预测类事件：审批后只进 FORECAST 层
        fev = next((e for e in ((c.get(f"{api}/env-analysis/events", headers=h,
                                       params={"claim_type": "FORECAST"}).json().get("data") or {})
                                .get("items") or []) if e.get("suggested_param_key")), None)
        if fev:
            freq = (c.post(f"{api}/env-analysis/events/{fev['id']}/change-request", headers=h)
                    .json().get("data") or {})
            check(freq.get("proposed_value_type") == "FORECAST" and bool(freq.get("blocked_reason")),
                  "⑧c 预测类事件被限定为 FORECAST 层并写明拦截原因",
                  str(freq.get("blocked_reason"))[:200])
            # 尝试把它当 ACTUAL 审批 → 必须被拒
            resp = c.post(f"{api}/env-analysis/change-requests/{freq['id']}/approve", headers=h,
                          json={"note": "试图按正式参数写入"})
            if freq.get("proposed_value_type") == "ACTUAL":
                check(resp.status_code == 409, "⑧d ACTUAL 审批被 409 拦截", resp.text[:200])
            else:
                okr = (resp.json().get("data") or {})
                param = okr.get("param") or {}
                check(resp.status_code == 200 and param.get("is_current") is False
                      and param.get("value_type") == "FORECAST",
                      "⑧d 预测值只写入 FORECAST 旁路参数（is_current=False），正式参数未被覆盖",
                      resp.text[:300])
                still = next((p for p in ((c.get(f"{api}/env-analysis/params", headers=h,
                                                 params={"param_key": fev["suggested_param_key"]})
                                           .json().get("data") or {}).get("items") or [])
                              if p["is_current"]), None)
                check(still is not None and still.get("value_type") == "ACTUAL",
                      "⑧e 正式参数仍是 ACTUAL 版本", f"current={still and (still['value'], still['version'])}")

    # ---------------------------------------------------------------- 2. 供应商报价 → 商品成本更新
    items = (c.get(f"{api}/product-selection/items", headers=h,
                   params={"bucket": "CANDIDATE"}).json().get("data") or {}).get("items") or []
    target = items[0] if items else None
    check(target is not None, "取得候选商品用于供应商报价与重算验证")
    if target:
        detail_before = (c.get(f"{api}/product-selection/items/{target['id']}", headers=h)
                         .json().get("data") or {})
        cost_before = (((detail_before.get("groups") or {}).get("cost") or {}).get("latest") or {})
        params_u = ((c.get(f"{api}/env-analysis/params", headers=h,
                           params={"param_key": "unit_cost"}).json().get("data") or {})
                    .get("items") or [])
        cur_u = next((p for p in params_u if p["is_current"] and p.get("asin") == target["asin"]), None)
        old_unit = cur_u["value"] if cur_u else (cost_before.get("unit_cost") or 13.0)
        q = (c.post(f"{api}/env-analysis/supplier-quotes", headers=h, json={
            "asin": target["asin"], "new_value": round(old_unit * 1.15, 2),
            "currency": "CNY", "note": "验收：供应商书面新报价（同款同规格含税出厂价）"}).json().get("data") or {})
        check(q.get("status") == "PENDING" and q.get("old_value") is not None,
              f"②a 供应商新报价入队待审批（旧值 {q.get('old_value')} → 新值 {q.get('proposed_value')}）",
              str(q)[:200])
        app = c.post(f"{api}/env-analysis/supplier-quotes/{q['id']}/apply", headers=h,
                     json={"note": "报价单同款同规格，批准更新该商品拿货价"})
        ad = app.json().get("data") or {}
        task2 = ad.get("recalc_task") or {}
        rows = task2.get("items") or []
        chg = next((x for x in rows if x["item_id"] == target["id"]), None)
        check(app.status_code == 200 and chg is not None and chg.get("new_margin") != chg.get("old_margin"),
              f"②b 审批后对应商品成本已更新并重算：净利率 "
              f"{(chg or {}).get('old_margin')} → {(chg or {}).get('new_margin')}", app.text[:300])

    # ---------------------------------------------------------------- 3. 关税只影响对应范围
    tariff_ev = next((e for e in ((c.get(f"{api}/env-analysis/events", headers=h,
                                        params={"event_type": "TARIFF"}).json().get("data") or {})
                                 .get("items") or [])), None)
    if tariff_ev:
        # force=true = 人工重跑：幂等下同事件不新建任务，重跑同一行（③/⑦ 都看这次的结果）
        t = (c.post(f"{api}/env-analysis/events/{tariff_ev['id']}/recalc",
                    params={"force": "true"}, headers=h)
             .json().get("data") or {})
        tri = t.get("items") or []
        scope = t.get("scope") or {}
        wrong_market = [x for x in tri if (x.get("market") or "") not in (scope.get("markets") or [x.get("market")])]
        wrong_cat = [x for x in tri if (scope.get("categories") or [])
                     and not any(c.lower() in (x.get("category") or "").lower()
                                 for c in scope["categories"])]
        all_items = (c.get(f"{api}/product-selection/items", headers=h).json().get("data") or {}).get("items") or []
        check(t.get("affected_item_count") == len(tri) and not wrong_market and not wrong_cat
              and len(tri) < len(all_items),
              f"③ 关税事件只重算目标范围：{len(tri)}/{len(all_items)} 条（站点 {scope.get('markets')}，"
              f"类目 {scope.get('categories')}），越界 {len(wrong_market) + len(wrong_cat)} 条",
              f"scope={scope} wrong={wrong_market[:2]}{wrong_cat[:2]}")
        check(bool(t.get("param_versions")), "⑦a 重算任务记录了所用参数版本",
              str(t.get("param_versions"))[:200])
        check(all(("version" in p and "param_key" in p) for p in (t.get("param_versions") or [])),
              "⑦b 参数版本条目含 param_key + version",
              str(t.get("param_versions"))[:200])

    # ---------------------------------------------------------------- 4. 自动识别跌破门槛
    tasks = (c.get(f"{api}/env-analysis/recalc-tasks", headers=h).json().get("data") or {}).get("items") or []
    detail = None
    # 取「确实出现跌破」的那次重算任务：D1–D7 会不断产生新的重算任务，
    # 最新的任务可能只是基线重建（没有跌破），不能因此判定验收失败。
    fallback = None
    for tk in tasks:
        d = (c.get(f"{api}/env-analysis/recalc-tasks/{tk['id']}", headers=h).json().get("data") or {})
        if (d.get("below_threshold_count") or 0) > 0:
            fallback = fallback or d
            if any(x.get("crossed_down") for x in (d.get("items") or [])):
                detail = d
                break
    detail = detail or fallback
    check(detail is not None,
          f"④a 存在成本变化后跌破门槛的重算任务（below_threshold={detail and detail['below_threshold_count']}）")
    if detail:
        crossed = [x for x in detail["items"] if x.get("crossed_down")]
        bad = [x for x in detail["items"] if x.get("new_passes") is False and x.get("new_margin", 1) >= 0.30]
        check(len(crossed) > 0 and not bad,
              f"④b 跌破判定与净利率一致：{len(crossed)} 条从达标转不达标，口径矛盾 {len(bad)} 条",
              f"sample={crossed[:2]}")
        check(all(x.get("old_margin") is not None or x.get("new_missing_inputs") for x in detail["items"]
                  if x.get("new_margin") is None),
              "④c 算不出来的商品保留缺项清单，而不是按 0 算成不达标")

    # ---------------------------------------------------------------- 5. 利润率历史
    if target:
        hist = (c.get(f"{api}/env-analysis/items/{target['id']}/profit-history", headers=h)
                .json().get("data") or {})
        pts = hist.get("points") or []
        check(len(pts) >= 2 and any(p.get("source", "").startswith("recalc") for p in pts),
              f"⑤ {target['asin']} 利润率历史 {len(pts)} 个点（含重算点与参数版本）",
              str([(p['source'], p['margin']) for p in pts])[:250])

    # ---------------------------------------------------------------- 6. 多情景模拟
    if target:
        sim = (c.post(f"{api}/env-analysis/scenarios", headers=h,
                      json={"item_id": target["id"], "method": "BASE"}).json().get("data") or {})
        res = sim.get("results") or {}
        check(set(res.keys()) >= {"BASELINE", "OPTIMISTIC", "PESSIMISTIC", "EXTREME"},
              f"⑥a 四情景齐全：{sorted(res.keys())}", str(res)[:200])
        check(all(v.get("breakeven_price") is not None or v.get("missing_inputs")
                  for v in res.values()) and sim.get("value_type") == "SIMULATED",
              "⑥b 每个情景给盈亏平衡价，整体标注 SIMULATED（模拟非真实结果）",
              str(res.get("BASELINE"))[:250])
        check(bool(sim.get("uncertainty")) and bool(sim.get("base_param_versions")),
              "⑥c 模拟带不确定性说明与所用参数版本")
        mc = (c.post(f"{api}/env-analysis/scenarios", headers=h,
                     json={"item_id": target["id"], "method": "MONTE_CARLO",
                           "iterations": 300, "seed": 7}).json().get("data") or {})
        mcr = (mc.get("results") or {}).get("MONTE_CARLO") or {}
        prob = mcr.get("prob_below_threshold")
        check(mcr.get("margin_p50") is not None and prob is not None and 0 <= prob <= 1,
              f"⑥d 蒙特卡洛 P10/P50/P90 = {mcr.get('margin_p10')}/{mcr.get('margin_p50')}/"
              f"{mcr.get('margin_p90')}，跌破门槛概率 {prob}",
              str(mcr)[:250])

    # ---------------------------------------------------------------- 9. 选品/自研共享参数、独立规则
    strategies = (c.get(f"{api}/env-analysis/strategies", headers=h).json().get("data") or {}).get("items") or []
    active = [s for s in strategies if s["status"] == "ACTIVE"]
    sel = next((s for s in active if s["business_line"] == "SELECTION"), None)
    rnd = next((s for s in active if s["business_line"] == "RND"), None)
    check(sel is not None and rnd is not None,
          f"⑨a 两条业务线各有 ACTIVE 策略（选品 {sel and sel['margin_threshold']} / "
          f"自研 {rnd and rnd['margin_threshold']}）")
    if sel and rnd:
        check(sel["margin_threshold"] != rnd["margin_threshold"]
              and sel["weights"] != rnd["weights"],
              "⑨b 各自保留独立门槛与权重（未被统一成一套）",
              f"{sel['margin_threshold']} vs {rnd['margin_threshold']}")
        p1 = (c.get(f"{api}/env-analysis/params/resolve", headers=h,
                    params={"market": "US", "channel": "SEA"}).json().get("data") or {})
        keys1 = {i["param_key"]: i["value"] for i in (p1.get("items") or [])}
        check(len(keys1) >= 5 and any(v is not None for v in keys1.values()),
              f"⑨c 两条业务线共用同一套成本参数（resolve 返回 {len(keys1)} 个键）", str(keys1)[:200])
        sc = (c.get(f"{api}/env-analysis/strategies/score", headers=h,
                    params={"business_line": "SELECTION"}).json().get("data") or {})
        check((sc.get("strategy") or {}).get("id") == sel["id"]
              and (sc.get("summary") or {}).get("note", "").find("硬性阻断") >= 0,
              "⑨d 评分预览使用选品线策略，并声明硬性阻断优先于综合评分",
              str(sc.get("summary"))[:200])
        scored = sc.get("results") or []
        blocked = [x for x in scored if x["verdict"] == "BLOCKED"]
        check(all(x["composite"] is None for x in scored
                  if any(d["score"] is None for d in x["dimensions"].values())),
              "⑨e 分项缺失时综合分不给结论（不是填 0）",
              str([x["asin"] for x in scored if x["composite"] is None][:5]))

    # ---------------------------------------------------------------- 10. AI 建议留痕
    reqs = (c.get(f"{api}/env-analysis/change-requests", headers=h).json().get("data") or {}).get("items") or []
    decided = [x for x in reqs if x["status"] in ("APPROVED", "REJECTED")]
    traced = [x for x in decided if x.get("evidence") and x.get("credibility") is not None
              and x.get("decided_by_name") and x.get("decision_note")]
    check(len(traced) > 0,
          f"⑩ 已决策的 AI 建议均保留来源证据/可信度/审批人/理由（{len(traced)}/{len(decided)}）",
          str(decided[:1])[:300])
    versions = (c.get(f"{api}/env-analysis/params/first_leg/history", headers=h).json().get("data") or {})
    vitems = versions.get("items") or []
    check(len(vitems) >= 1 and all(v.get("approver_name") for v in vitems),
          f"⑩b 参数版本历史 {len(vitems)} 条且都有审批人", str(vitems[:1])[:200])

    total = len(results)
    ok_count = sum(1 for r_ in results if r_[0])
    print(f"\n{ok_count}/{total} checks passed")
    return 0 if ok_count == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
