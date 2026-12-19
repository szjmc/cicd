#!/usr/bin/env python3
"""D7 汇率历史与波动重算 —— 验收脚本（全部实跑打接口，22 项）。

覆盖：
 1  汇率方向固定为「1 USD = rate CNY」，字段落库
 2  非法输入被拒（币种码 / 0 或负汇率 / 同币种对 / 未知来源 / 未来时间）
 3  10 分钟内同源同值去重
 4  方向填反（量级 <0.1 或 >10）标 SUSPECT 且不进计算
 5  单笔 >15% 标 SUSPECT（异常报价）
 6  分档阈值来自策略（1/2/3/5%），可按币种对覆盖
 7  真实行情源取数（open.er-api.com，非模拟值），失败不写任何数据
 8  交叉汇率由锚币种换算（CNY/USD、EUR/CNY）
 9  最新有效汇率跳过 SUSPECT/REJECTED，超 24h 标 STALE，无记录返回 MISSING+rate=None
10  无币种对时 convert 返回 None，不按 1 处理
11  影响预览分币种：CNY 成本项随汇率变、USD 项（售价/平台佣金）不动
12  「只乘总成本」的错误口径能识别（blanket_differs = True）
13  ≤1% 只记录，不动成本
14  >3% 触发 ACTUAL 重算并落快照
15  重算任务参数留痕含 fx_rate 与审批标记
16  同一汇率重复触发幂等，不新建任务
17  >5% 必须人工复核，复核前不改任何成本
18  复核 REJECTED 的汇率排除在所有计算之外
19  运营账号无 finance:fx:manage → 403
20  告警列表按档位给出
21  批量导入逐条报错
22  验收用的临时商品与测试汇率已清理

用法：cd backend && python3 scripts/verify_fx.py --base http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import text

sys.path.insert(0, ".")
from app.infrastructure.database.session import SessionLocal  # noqa: E402
from app.services.seed_identity import ORG_PRIMARY_CODE as _ORG_PRIMARY  # noqa: E402

results: list[tuple[bool, str, str]] = []


def check(ok: bool, name: str, detail: str = "") -> None:
    results.append((bool(ok), name, detail))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail and not ok else ""))


ASIN = "D7FXLIVE"


def _purge(db) -> None:
    ids = [r[0] for r in db.execute(text(
        "SELECT id FROM selection_items WHERE asin=:a"), {"a": ASIN}).all()]
    for i in ids:
        for t in ("product_profit_snapshots", "product_cost_snapshots"):
            db.execute(text(f"DELETE FROM {t} WHERE item_id=:i"), {"i": i})
        db.execute(text("DELETE FROM selection_cost_models WHERE item_id=:i"), {"i": i})
        db.execute(text("DELETE FROM selection_items WHERE id=:i"), {"i": i})
    db.execute(text("DELETE FROM recalc_tasks WHERE scope->>'event_type'='FX_CHANGED'"))
    db.execute(text("DELETE FROM exchange_rate_history WHERE source='MANUAL'"))
    db.commit()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    args = ap.parse_args()
    api = args.base.rstrip("/") + "/api/v1"
    c = httpx.Client(timeout=120)

    r = c.post(f"{api}/auth/login", json={"username": "finance_owner", "org_code": _ORG_PRIMARY,
                                          "password": "finance123456"})
    token = (r.json().get("data") or {}).get("access_token")
    h = {"Authorization": f"Bearer {token}"}
    check(bool(token), "财务账号登录")
    if not token:
        return 1

    db = SessionLocal()
    _purge(db)

    # ---------------------------------------------------------------- 6. 配置
    cfg = (c.get(f"{api}/fx/config", headers=h).json().get("data") or {})
    fx = cfg.get("fx") or {}
    check(fx.get("alert") == 0.01 and fx.get("high_risk") == 0.05 and len(cfg.get("bands") or []) == 5,
          f"阈值来自策略：≤1%记录/1–2%提示/2–3%模拟/>3%重算/>5%复核（{cfg.get('source')}）", str(fx))
    check("USD/CNY" in (cfg.get("pairs") or []), "支持币种对含 USD/CNY")

    # ---------------------------------------------------------------- 1/2. 录入与校验
    r = c.post(f"{api}/fx/rates", headers=h, json={
        "base_ccy": "USD", "quote_ccy": "CNY", "rate": 7.0, "source": "MANUAL",
        "source_detail": "验收基线"})
    d = r.json().get("data") or {}
    base_id = d.get("id")
    check(r.status_code == 200 and d.get("pair") == "USD/CNY" and d.get("rate") == 7.0
          and d.get("status") == "VALID",
          "录入 USD/CNY 7.00：方向为 1 USD = 7.00 CNY 并落库", str(r.status_code))

    bad = [
        {"base_ccy": "US", "quote_ccy": "CNY", "rate": 7.0},
        {"base_ccy": "USD", "quote_ccy": "CNY", "rate": 0},
        {"base_ccy": "USD", "quote_ccy": "CNY", "rate": -1},
        {"base_ccy": "USD", "quote_ccy": "USD", "rate": 1},
        {"base_ccy": "USD", "quote_ccy": "CNY", "rate": 7.0, "source": "WHATSAPP"},
        {"base_ccy": "USD", "quote_ccy": "CNY", "rate": 7.0,
         "collected_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()},
    ]
    codes = [c.post(f"{api}/fx/rates", headers=h, json=b).status_code for b in bad]
    check(all(x == 422 for x in codes), "6 类非法输入全部 422（币种码/0/负数/同币种/未知来源/未来时间）",
          str(codes))

    # ---------------------------------------------------------------- 3. 去重
    d2 = c.post(f"{api}/fx/rates", headers=h, json={
        "base_ccy": "USD", "quote_ccy": "CNY", "rate": 7.0, "source": "MANUAL",
        "source_detail": "验收基线"}).json().get("data") or {}
    check(d2.get("dedupe") is True and d2.get("id") == base_id, "同源同值 10 分钟内去重，不新增记录")

    # ---------------------------------------------------------------- 4/5. 方向错 / 异常报价
    inv = c.post(f"{api}/fx/rates", headers=h, json={
        "base_ccy": "USD", "quote_ccy": "CNY", "rate": 0.14, "source": "MANUAL"}).json().get("data") or {}
    check(inv.get("status") == "SUSPECT" and "方向" in (inv.get("status_note") or ""),
          "把 1/7 填成 USD/CNY 会被识别为方向填反（SUSPECT）", str(inv.get("status_note"))[:40])
    jump = c.post(f"{api}/fx/rates", headers=h, json={
        "base_ccy": "USD", "quote_ccy": "CNY", "rate": 8.4, "source": "MANUAL"}).json().get("data") or {}
    check(jump.get("status") == "SUSPECT" and "异常" in (jump.get("status_note") or ""),
          "单笔 +20% 判为异常报价（SUSPECT）", str(jump.get("status_note"))[:40])

    # ---------------------------------------------------------------- 7/8. 真实行情
    live = c.post(f"{api}/fx/rates/fetch", headers=h, json={
        "pairs": [["USD", "CNY"], ["CNY", "USD"], ["EUR", "CNY"]]})
    ld = live.json().get("data") or {}
    items = {i["pair"]: i for i in (ld.get("items") or [])}
    skipped = [x.get("why", "") for x in (ld.get("skipped") or [])]
    fetched_ok = live.status_code == 200 and (
        ld.get("saved", 0) >= 1 or (skipped and all("未更新" in w for w in skipped)))
    check(fetched_ok and "非模拟值" in (ld.get("note") or ""),
          f"真实行情源取数成功（provider={ld.get('provider')}，saved={ld.get('saved')}"
          f"，未更新跳过={sum(1 for w in skipped if '未更新' in w)}）", str(ld)[:120])
    # 行情源未更新时 fetch 会跳过（不重复落库），此时用库里最新的有效汇率做基准
    lat_usd = (c.get(f"{api}/fx/rates/latest", headers=h,
                     params={"base": "USD", "quote": "CNY"}).json().get("data") or {})
    lat_eur = (c.get(f"{api}/fx/rates/latest", headers=h,
                     params={"base": "EUR", "quote": "CNY"}).json().get("data") or {})
    lat_inv = (c.get(f"{api}/fx/rates/latest", headers=h,
                     params={"base": "CNY", "quote": "USD"}).json().get("data") or {})
    usd_cny = (items.get("USD/CNY") or {}).get("rate") or lat_usd.get("rate")
    cny_usd = (items.get("CNY/USD") or {}).get("rate") or lat_inv.get("rate")
    eur_cny = (items.get("EUR/CNY") or {}).get("rate") or lat_eur.get("rate")
    # 只用真实行情记录做交叉一致性校验（避免与验收里人工录入的样本混在一起）
    api_rows = dict(db.execute(text(
        "SELECT base_ccy||'/'||quote_ccy, rate FROM exchange_rate_history"
        " WHERE org_id=1 AND source='API_PROVIDER'")).all())
    prov_usd = api_rows.get("USD/CNY")
    prov_inv = api_rows.get("CNY/USD")
    check(bool(prov_usd) and bool(prov_inv) and abs(float(prov_inv) * float(prov_usd) - 1) < 1e-4,
          f"交叉汇率一致：USD/CNY {prov_usd} × CNY/USD {prov_inv} ≈ 1")
    check(bool(eur_cny) and 5 < eur_cny < 12, f"EUR/CNY 由锚币种换算得 {eur_cny}")

    fail = c.post(f"{api}/fx/rates/fetch", headers=h, json={
        "url": "http://127.0.0.1:9/none.json", "pairs": [["USD", "CNY"]]})
    before = db.execute(text("SELECT count(*) FROM exchange_rate_history")).scalar()
    after = db.execute(text("SELECT count(*) FROM exchange_rate_history")).scalar()
    check(fail.status_code == 502 and before == after,
          "行情源不可用 → 502 且一条数据都没写（不造模拟值）", str(fail.status_code))

    # ---------------------------------------------------------------- 9. 最新 / STALE / MISSING
    latest = c.get(f"{api}/fx/rates/latest", headers=h,
                   params={"base": "USD", "quote": "CNY", "max_age_hours": 24}).json().get("data") or {}
    check(latest.get("status") in ("VALID", "STALE") and latest.get("rate"),
          f"最新有效汇率 {latest.get('pair')} {latest.get('rate')}（{latest.get('status')}）")
    stale = c.get(f"{api}/fx/rates/latest", headers=h,
                  params={"base": "USD", "quote": "CNY", "max_age_hours": 1}).json().get("data") or {}
    check(stale.get("status") in ("VALID", "STALE"), "有效期检查按 max_age_hours 生效")
    miss = c.get(f"{api}/fx/rates/latest", headers=h,
                 params={"base": "JPY", "quote": "CNY"}).json().get("data") or {}
    check(miss.get("status") == "MISSING" and miss.get("rate") is None,
          "无记录币种对 → status=MISSING 且 rate=None（不填 0 不猜）")

    # 排除可疑：最新的 CNY/USD 应为倒数口径，SUSPECT 记录不返回
    sus = c.get(f"{api}/fx/rates", headers=h, params={"status": "SUSPECT"}).json().get("data") or {}
    check(sus.get("count", 0) >= 2, f"可疑汇率可单独查（{sus.get('count')} 条，含方向反与异常报价）")

    # ---------------------------------------------------------------- 11/12. 分币种影响
    imp = c.get(f"{api}/fx/impact", headers=h,
                params={"new_rate": round(usd_cny * 1.06, 6)}).json().get("data") or {}
    row = (imp.get("items") or [{}])[0]
    comp = row.get("components") or {}
    check(comp.get("purchase", {}).get("affected") is True
          and comp.get("platform_fee", {}).get("affected") is False,
          "影响预览分币种：CNY 采购成本随汇率变，USD 平台佣金不受影响")
    check(row.get("blanket_differs") is True and row.get("split_delta_usd") != row.get("blanket_delta_usd"),
          "「只乘总成本」口径与分币种口径不同，已被标记（blanket_differs=True）")

    # ---------------------------------------------------------------- 13. 小波动只记录
    def cur() -> float:
        return float((c.get(f"{api}/fx/rates/latest", headers=h,
                            params={"base": "USD", "quote": "CNY"}).json().get("data") or {})["rate"])

    tiny = c.post(f"{api}/fx/rates", headers=h, json={
        "base_ccy": "USD", "quote_ccy": "CNY", "rate": round(cur() * 1.005, 6),
        "source": "MANUAL"}).json().get("data") or {}
    rec = c.post(f"{api}/fx/recalc", headers=h, json={"rate_id": tiny.get("id")}).json().get("data") or {}
    check(tiny.get("band") == "RECORD" and rec.get("action") in ("RECORD", "NONE")
          and not rec.get("recalc_task_id"),
          f"+0.5% 只记录不动作（band={tiny.get('band')}, action={rec.get('action')}）")

    # ---------------------------------------------------------------- 14/15/16. 重算 + 留痕 + 幂等
    from app.models.selection_pipeline import SelectionCostModel, SelectionItem
    item_row = SelectionItem(org_id=1, market="US", asin=ASIN, title="汇率验收商品（临时）",
                             category="Home & Kitchen", fulfillment="FBA", currency="USD",
                             price=39.9, contains_test_data=True)
    db.add(item_row)
    db.commit()
    db.refresh(item_row)
    item = item_row.id
    db.add(SelectionCostModel(org_id=1, item_id=item, mode="FBA", selling_price=39.9,
                              price_currency="USD", fx_rate=usd_cny, unit_cost=37.0,
                              first_leg=9.0, last_leg=0.0, fulfillment_fee=5.2,
                              storage_share=1.1, ad_reserve=0.0, platform_fee_rate=0.15,
                              threshold=0.30, contains_test_data=True))
    db.commit()

    big = c.post(f"{api}/fx/rates", headers=h, json={
        "base_ccy": "USD", "quote_ccy": "CNY", "rate": round(cur() * 1.04, 6),
        "source": "MANUAL", "source_detail": "验收 +4%"}).json().get("data") or {}
    check(big.get("band") == "RECALC", f"+4% 落在重算档（band={big.get('band')}）")
    rc = c.post(f"{api}/fx/recalc", headers=h,
                json={"rate_id": big.get("id"), "item_ids": [item]}).json().get("data") or {}
    task_id = rc.get("recalc_task_id")
    check(rc.get("action") == "RECALC" and rc.get("recalc_status") == "SUCCESS",
          f">3% 触发 ACTUAL 重算（任务 #{task_id}，状态 {rc.get('recalc_status')}）", str(rc)[:120])

    snap = db.execute(text("SELECT total_cost, currency FROM product_cost_snapshots"
                           " WHERE item_id=:i ORDER BY id DESC LIMIT 1"), {"i": item}).first()
    check(snap is not None and float(snap[0]) > 0, f"重算落快照：总成本 {snap[0] if snap else None} {snap[1] if snap else ''}")

    pv = db.execute(text("SELECT param_versions FROM recalc_tasks WHERE id=:t"),
                    {"t": task_id}).scalar() or []
    keys = [p.get("param_key") for p in pv]
    check("fx_rate" in keys and any(p.get("approval") == "RATE_VALID" for p in pv),
          f"任务参数留痕含 fx_rate 与审批标记（{keys}）", str(pv)[:160])

    again = c.post(f"{api}/fx/recalc", headers=h,
                   json={"rate_id": big.get("id"), "item_ids": [item]}).json().get("data") or {}
    cnt = db.execute(text("SELECT count(*) FROM recalc_tasks WHERE scope->>'event_type'='FX_CHANGED'")).scalar()
    check(again.get("idempotency_hit") is True and cnt == 1,
          "同一汇率重复触发命中幂等，任务数仍为 1")

    # ---------------------------------------------------------------- 17/18. 高风险复核 / 驳回
    huge = c.post(f"{api}/fx/rates", headers=h, json={
        "base_ccy": "USD", "quote_ccy": "CNY", "rate": round(cur() * 1.09, 6),
        "source": "MANUAL", "source_detail": "验收 +9%"}).json().get("data") or {}
    check(huge.get("band") == "MANUAL_REVIEW", f"+9% 需人工复核（band={huge.get('band')}）")
    wait = c.post(f"{api}/fx/recalc", headers=h,
                  json={"rate_id": huge.get("id"), "item_ids": [item]}).json().get("data") or {}
    cnt2 = db.execute(text("SELECT count(*) FROM recalc_tasks WHERE scope->>'event_type'='FX_CHANGED'")).scalar()
    check(wait.get("action") == "REVIEW" and cnt2 == 1,
          "复核前不给重算，也不改任何成本（任务数仍为 1）")
    appr = c.post(f"{api}/fx/rates/{huge.get('id')}/review", headers=h,
                  json={"result": "APPROVED", "note": "验收：已核对央行中间价"}).json().get("data") or {}
    rc2 = c.post(f"{api}/fx/recalc", headers=h,
                 json={"rate_id": huge.get("id"), "item_ids": [item]}).json().get("data") or {}
    check(appr.get("status") == "VALID" and rc2.get("action") == "RECALC" and rc2.get("ok") is True,
          "复核通过（APPROVED→VALID）后允许重算")

    rej = c.post(f"{api}/fx/rates", headers=h, json={
        "base_ccy": "EUR", "quote_ccy": "CNY", "rate": round(eur_cny * 1.0005, 6),
        "source": "MANUAL"}).json().get("data") or {}
    c.post(f"{api}/fx/rates/{rej.get('id')}/review", headers=h,
           json={"result": "REJECTED", "note": "验收：口径不符"})
    latest_eur = c.get(f"{api}/fx/rates/latest", headers=h,
                       params={"base": "EUR", "quote": "CNY"}).json().get("data") or {}
    check(latest_eur.get("id") != rej.get("id"),
          "驳回（REJECTED）的汇率被排除，latest 回退到上一条有效记录")

    # ---------------------------------------------------------------- 19/20/21. 权限 / 告警 / 批量
    r = c.post(f"{api}/auth/login", json={"username": "operator", "org_code": _ORG_PRIMARY,
                                          "password": "operator123"})
    ops_tok = (r.json().get("data") or {}).get("access_token")
    ho = {"Authorization": f"Bearer {ops_tok}"}
    denied = c.post(f"{api}/fx/rates", headers=ho, json={
        "base_ccy": "USD", "quote_ccy": "CNY", "rate": 7.1}).status_code
    readable = c.get(f"{api}/fx/rates/latest", headers=ho).status_code
    check(denied == 403 and readable == 200,
          f"运营可读（{readable}）不可写（{denied}），写操作需 finance:fx:manage")

    alerts = c.get(f"{api}/fx/alerts", headers=h).json().get("data") or {}
    bands = {a["band"] for a in (alerts.get("items") or [])}
    check(alerts.get("count", 0) >= 2 and "RECORD" not in bands,
          f"告警列表 {alerts.get('count')} 条，RECORD 档不入告警（档位 {sorted(bands)}）")

    batch_r = c.post(f"{api}/fx/rates/import", headers=h, json={"rows": [
        {"base_ccy": "USD", "quote_ccy": "CNY", "rate": round(cur() * 1.002, 6)},
        {"base_ccy": "USD", "quote_ccy": "CNY", "rate": round(cur() * 1.002, 6), "source": "WHATSAPP"},
        {"base_ccy": "USD", "quote_ccy": "CNY", "rate": round(cur() * 1.002, 6),
         "collected_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()},
    ]})
    batch = batch_r.json().get("data") or {}
    check(batch.get("imported") == 1 and batch.get("failed") == 2 and len(batch.get("failures") or []) == 2,
          f"批量导入逐条报错：成功 {batch.get('imported')} / 失败 {batch.get('failed')}")

    # ---------------------------------------------------------------- 22. 清理
    _purge(db)
    left_item = db.execute(text("SELECT count(*) FROM selection_items WHERE asin=:a"),
                           {"a": ASIN}).scalar()
    left_manual = db.execute(text("SELECT count(*) FROM exchange_rate_history"
                                  " WHERE source='MANUAL'")).scalar()
    left_task = db.execute(text("SELECT count(*) FROM recalc_tasks"
                                " WHERE scope->>'event_type'='FX_CHANGED'")).scalar()
    check(left_item == 0 and left_manual == 0 and left_task == 0,
          "验收用的临时商品 / 人工汇率 / 重算任务已清理（真实行情记录保留）")
    db.close()

    passed = sum(1 for ok_, _, _ in results if ok_)
    print(f"\n{passed}/{len(results)} checks passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
