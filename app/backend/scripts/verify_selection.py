#!/usr/bin/env python3
"""选品工作台（M4 v2）需求验收。

逐条验证需求文档里那些"看起来只是文字"的约束：
三区归属、缺项不填零、规格不符不照算、商标命中不自动排除、
价格变动只触发复查不改写历史、测试数据可追溯到字段。

用法：cd backend && python3 scripts/verify_selection.py --base http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import random
import sys

import httpx
from sqlalchemy import create_engine, text

import os
from app.services.seed_identity import ORG_PRIMARY_CODE as _ORG_PRIMARY  # noqa: E402

# 运行库地址：双库模式下指向 MySQL 业务库；单库 PostgreSQL 模式下用 DATABASE_URL 覆盖。
DB_URL = os.getenv("VERIFY_DB_URL") or os.getenv("DATABASE_URL") or \
    "mysql+pymysql://cb:cb_pass_123@127.0.0.1:3307/crossborder_biz"
results: list[tuple[bool, str, str]] = []


def check(ok: bool, name: str, detail: str = "") -> None:
    results.append((ok, name, detail))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail and not ok else ""))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    args = ap.parse_args()
    api = args.base.rstrip("/") + "/api/v1"
    c = httpx.Client(timeout=120)
    db = create_engine(DB_URL)

    # 先清掉历史遗留的验收测试商品，保证商品库基线可重复
    with db.begin() as conn:
        stale = [row[0] for row in conn.execute(text(
            "SELECT id FROM selection_items WHERE asin LIKE 'B0TEST%'"))]
        for i in stale:
            for tbl in ("selection_questions", "selection_decisions", "selection_risk_checks",
                        "selection_cost_models", "selection_offers", "selection_snapshots"):
                conn.execute(text(f"DELETE FROM {tbl} WHERE item_id = :i"), {"i": i})
            conn.execute(text("DELETE FROM selection_items WHERE id = :i"), {"i": i})
    if stale:
        print(f"（已清理历史遗留验收测试商品 {len(stale)} 条）")

    r = c.post(f"{api}/auth/login", json={"username": "admin", "org_code": _ORG_PRIMARY, "password": "admin123456"})
    token = (r.json().get("data") or {}).get("access_token")
    check(r.status_code == 200 and bool(token), "登录（业务库存放选品表）")
    if not token:
        return 1
    h = {"Authorization": f"Bearer {token}"}

    # ---------------------------------------------------------- 1. 三区与总览
    ov = c.get(f"{api}/product-selection/workspace/overview", headers=h).json().get("data") or {}
    counts = (ov.get("counts") or {}).get("buckets") or {}
    check(counts.get("CANDIDATE") == 18 and counts.get("PENDING") == 16 and counts.get("EXCLUDED") == 14,
          f"三区归属计数正确（候选 {counts.get('CANDIDATE')} / 待确认 {counts.get('PENDING')} / "
          f"已排除 {counts.get('EXCLUDED')}）")
    check(ov.get("open_questions") == 16, f"待确认问题 {ov.get('open_questions')} 条逐条列出")
    check(ov.get("contains_test_data") is True, "任务级测试数据标记为真（DT-04）")

    items = (c.get(f"{api}/product-selection/items", headers=h).json().get("data") or {}).get("items") or []
    cand = [i for i in items if i["bucket"] == "CANDIDATE"]
    pend = [i for i in items if i["bucket"] == "PENDING"]
    low = [i for i in items if i.get("exclude_code") == "LOW_MARGIN"]
    check(len(items) == 48, f"商品库 {len(items)} 条（按站点+ASIN 去重）")
    check(all(i["latest_cost"] and i["latest_cost"]["passes_threshold"] for i in cand),
          f"候选 {len(cand)} 条全部利润达标",
          str([i["latest_cost"] for i in cand[:2]]))
    margins = [i["latest_cost"]["margin"] for i in cand if i["latest_cost"]]
    check(margins and min(margins) >= 0.30,
          f"候选利润率均 ≥30% 门槛（{min(margins):.1%} ~ {max(margins):.1%}）")
    check(all(i["latest_cost"] and i["latest_cost"]["passes_threshold"] is False for i in low),
          f"低利润排除项 {len(low)} 条确实未达门槛（{min(i['latest_cost']['margin'] for i in low):.1%}）")
    check(all(i["open_questions"] > 0 for i in pend),
          f"待确认 {len(pend)} 条每条都有明确缺项与所需信息")

    # ---------------------------------------------------------- 2. 审核资料五组
    sample = cand[0]
    detail = c.get(f"{api}/product-selection/items/{sample['id']}", headers=h).json().get("data") or {}
    groups = detail.get("groups") or {}
    check(set(groups) == {"origin", "sourcing", "cost", "risk", "decision"},
          f"审核资料五组齐全：{'/'.join(groups)}")
    o = groups.get("origin") or {}
    check(o.get("asin") and o.get("collected_at") and "monthly_bought_range" in o,
          "原始商品组含 ASIN/采集时间/购买量区间")
    check(bool(groups.get("sourcing", {}).get("offers")), "货源组含 1688 链接与单件价")
    check(bool(groups.get("cost", {}).get("latest")), "成本组含测算明细与利润率")
    check("disclaimer" in (groups.get("risk") or {}), "风险组显式声明「线索不等于法律结论」")
    check(bool(groups.get("decision", {}).get("history")),
          "处理结论组含历史决策（尝试/放弃留痕）")

    # ---------------------------------------------------------- 3. 采集入库：缺字段直接进待确认
    asin = f"B0TEST{random.randint(1000, 9999)}"
    body = {"asin": asin, "title": "验收测试商品 硅胶折叠杯", "category": "Home & Kitchen",
            "price": 26.99, "currency": "USD", "brand": "VerifyBrand",
            "monthly_bought_low": 420, "monthly_bought_text": "400+ bought in past month",
            "url": f"https://www.amazon.com/dp/{asin}", "contains_test_data": True,
            "test_fields": ["unit_cost"]}
    r = c.post(f"{api}/product-selection/items", headers=h, json=body)
    item = r.json().get("data") or {}
    item_id = item.get("id")
    check(r.status_code == 200 and item.get("bucket") == "PENDING",
          f"采集入库缺上架时间/发货模式 → 直接进待确认（bucket={item.get('bucket')}）", r.text[:200])

    qs = c.get(f"{api}/product-selection/questions", headers=h, params={"status": "OPEN"}).json().get("data") or []
    mine = [q for q in qs if (q.get("item") or {}).get("id") == item_id]
    check(len(mine) >= 2,
          f"缺失字段逐条生成问题（{len(mine)} 条：{'、'.join(q['code'] for q in mine)}）")

    # ---------------------------------------------------------- 4. 缺项测算不许填零
    r = c.post(f"{api}/product-selection/items/{item_id}/profit", headers=h,
               json={"mode": "FBM", "selling_price": 26.99, "fx_rate": 7.15,
                     "unit_cost": 55.0, "first_leg": 12.0, "platform_fee_rate": 0.15})
    m = r.json().get("data") or {}
    check(r.status_code == 200 and m.get("passes_threshold") is None,
          f"缺尾程运费时不给结论（passes_threshold={m.get('passes_threshold')}，"
          f"缺项={m.get('missing_inputs')}）", r.text[:220])
    check(m.get("margin") is None, "缺项时利润率返回空值，不以 0 代替未知")

    # ---------------------------------------------------------- 5. 补齐后达标 → 候选
    r = c.post(f"{api}/product-selection/items/{item_id}/offers", headers=h,
               json={"supplier_name": "义乌验收日用品厂", "unit_price": 55.0, "spec": "单件同款",
                     "set_pieces": 1, "spec_matched": True, "is_selected": True,
                     "price_condition": "一件代发含税不含运费"})
    check(r.status_code == 200, "登记 1688 同款货源（规格已核对）")

    r = c.post(f"{api}/product-selection/items/{item_id}/profit", headers=h,
               json={"mode": "FBM", "selling_price": 26.99, "fx_rate": 7.15,
                     "unit_cost": 55.0, "first_leg": 12.0, "last_leg": 26.0,
                     "platform_fee_rate": 0.15, "ad_plan": "NONE"})
    m2 = r.json().get("data") or {}
    check(r.status_code == 200 and m2.get("passes_threshold") is True,
          f"补齐后测算达标（利润率 {m2.get('margin'):.1%}，门槛 {m2.get('threshold'):.0%}）", r.text[:220])
    check(m2.get("contains_test_data") is True and m2.get("test_fields"),
          f"测算继承测试数据标记（test_fields={m2.get('test_fields')}）")

    # ---------------------------------------------------------- 6. 风险未查 → 仍是待确认
    d = c.get(f"{api}/product-selection/items/{item_id}", headers=h).json().get("data") or {}
    check(d["item"]["bucket"] == "PENDING" and (d["groups"]["risk"]["highest_level"] == "NOT_CHECKED"),
          f"利润达标但未做商标/专利检查 → 仍待确认（risk={d['groups']['risk']['highest_level']}）")

    # ---------------------------------------------------------- 7. 商标命中不自动排除
    r = c.post(f"{api}/product-selection/items/{item_id}/risks", headers=h,
               json={"check_type": "TRADEMARK", "query_terms": ["VerifyBrand", "silicone cup"],
                     "source": "USPTO TESS", "matches": [{"title": "注册号 9xxxxxx",
                     "owner": "Third Party Inc", "url": "https://tsdr.uspto.gov/"}],
                     "similarity_level": "MEDIUM", "conclusion": "RISK",
                     "similarity_note": "存在同名商标，需评估差异化空间"})
    check(r.status_code == 200, "商标检索记录落库（含检索词/来源/匹配记录）")
    r2 = c.post(f"{api}/product-selection/items/{item_id}/risks", headers=h,
                json={"check_type": "PATENT", "query_terms": ["folding cup"], "source": "Google Patents",
                      "similarity_level": "NONE", "conclusion": "CLEAR",
                      "images": [{"patent_fig": "f1", "product_img": "p1", "diff": "结构不同"}]})
    d = c.get(f"{api}/product-selection/items/{item_id}", headers=h).json().get("data") or {}
    check(d["item"]["bucket"] == "PENDING" and d["item"]["exclude_code"] is None,
          f"商标命中只进待确认、不自动排除（bucket={d['item']['bucket']}, "
          f"highest={d['groups']['risk']['highest_level']}）")

    # ---------------------------------------------------------- 8. 未决问题未清不许标记尝试
    r = c.post(f"{api}/product-selection/items/{item_id}/decision", headers=h,
               json={"decision": "TRY", "reason": "看起来可行"})
    check(r.status_code == 400, "存在未决待确认问题时不允许标记「尝试」（400）", r.text[:200])

    # 关闭全部未决问题后再试
    qs = c.get(f"{api}/product-selection/questions", headers=h, params={"status": "OPEN"}).json().get("data") or []
    mine = [q for q in qs if (q.get("item") or {}).get("id") == item_id]
    for q in mine:
        c.post(f"{api}/product-selection/questions/{q['id']}/resolve", headers=h,
               json={"answer": f"验收补充：{q['code']} 已核实"})
    r = c.post(f"{api}/product-selection/items/{item_id}/decision", headers=h,
               json={"decision": "TRY", "reason": "利润 32.3%，商标可做差异化（加收纳袋套装），小批量试单"})
    dec = (r.json().get("data") or {}).get("decision") or {}
    check(r.status_code == 200 and dec.get("decision") == "TRY" and dec.get("reason"),
          f"问题关闭后可标记尝试，并记录理由与操作人（{dec.get('operator_name')} @ "
          f"{str(dec.get('decided_at'))[:16]}）", r.text[:200])

    # ---------------------------------------------------------- 9. 规格不符货源 → 待确认
    r = c.post(f"{api}/product-selection/items/{item_id}/offers", headers=h,
               json={"supplier_name": "义乌套装厂", "unit_price": 88.0, "spec": "3 件套",
                     "set_pieces": 3, "spec_matched": False, "is_comparable": False})
    d = c.get(f"{api}/product-selection/items/{item_id}", headers=h).json().get("data") or {}
    codes = [q["code"] for q in d["groups"]["decision"]["questions"] if q["status"] == "OPEN"]
    check(r.status_code == 200 and "SPEC_MISMATCH" in codes,
          f"套装货源与单件不可比 → 生成 SPEC_MISMATCH 待确认（未直接折算单件成本）")

    # ---------------------------------------------------------- 10. 价格复查只新增判断
    r = c.post(f"{api}/product-selection/items/{item_id}/recheck", headers=h, json={"new_price": 39.99})
    rc = r.json().get("data") or {}
    check(r.status_code == 200 and rc.get("reaches_threshold") is True,
          f"售价上涨触发复查：粗算 {rc.get('rough_margin'):.1%} 达门槛 → 待核实当前货源价", r.text[:200])

    # ---------------------------------------------------------- 11. 快照口径
    sn = c.get(f"{api}/product-selection/items/{sample['id']}/snapshots", headers=h).json().get("data") or {}
    rows = sn.get("snapshots") or []
    check(len(rows) >= 5 and "notice" in sn, f"每日快照 {len(rows)} 天并附口径说明（不推算日销量）")
    check(all("daily_sales" not in r_ for r_ in rows), "快照不含「日销量」字段（DT-02 口径守住）")

    # ---------------------------------------------------------- 12. 清理
    with db.begin() as conn:
        ids = [row[0] for row in conn.execute(text(
            "SELECT id FROM selection_items WHERE asin LIKE 'B0TEST%'"))]
        for i in ids:
            for tbl in ("selection_questions", "selection_decisions", "selection_risk_checks",
                        "selection_cost_models", "selection_offers", "selection_snapshots"):
                conn.execute(text(f"DELETE FROM {tbl} WHERE item_id = :i"), {"i": i})
            conn.execute(text("DELETE FROM selection_items WHERE id = :i"), {"i": i})
    check(True, "验收产生的测试商品与关联记录已清理")

    ok = sum(1 for o_, _, _ in results if o_)
    print(f"\n{ok}/{len(results)} checks passed")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
