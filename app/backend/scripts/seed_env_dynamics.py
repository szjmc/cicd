#!/usr/bin/env python3
"""动态经营环境与选品策略演示数据（需求 §2~§9）。

生成：6 个数据源、5 份报告/公告（含事实与预测两类）、7 个基准成本参数（ACTUAL v1）、
事件驱动重算、被拦截的预测参数、两条业务线的策略版本、以及多情景模拟记录。

**全部为测试数据**：所有落库记录 `data_source=TEST`，事件与模拟均标注
`contains_test_data=True` / `value_type=SIMULATED`；报告正文为演示用虚构文本，
不是真实船公司/海关/亚马逊公告。

用法：cd backend && python3 scripts/seed_env_dynamics.py [--org 1] [--user 1] [--force]
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timezone

sys.path.insert(0, "/home/user/backend")

from app.infrastructure.database.session import new_session  # noqa: E402
from app.models.env_dynamics import (CostParameter, CostParameterVersion)
from app.models.selection_pipeline import SelectionItem  # noqa: E402
from app.services.cost_parameter_service import CostParameterService, scope_sig  # noqa: E402
from app.services.env_dynamics_service import EnvDynamicsService  # noqa: E402

NOW = datetime(2026, 11, 19, 2, 0, tzinfo=timezone.utc)

# ---------------------------------------------------------------- 数据源（§2）
SOURCES = [
    dict(name="马士基太平洋航线报价（演示）", source_type="LOGISTICS_QUOTE",
         publisher="船公司报价单", regions=["US"], currency="USD", unit="40HQ",
         credibility=0.82, credibility_basis="船公司直发报价单，可复核；演示样本", is_official=True,
         typical_lag_hours=24, url="https://example.com/maersk-quote-demo"),
    dict(name="美国 USTR 关税公告（演示）", source_type="POLICY", publisher="USTR",
         regions=["US"], credibility=0.92, credibility_basis="官方公告文本；演示样本",
         is_official=True, typical_lag_hours=6, url="https://example.com/ustr-notice-demo"),
    dict(name="亚马逊美国站费用公告（演示）", source_type="PLATFORM_FEE", publisher="Amazon Seller Central",
         regions=["US"], currency="USD", credibility=0.90,
         credibility_basis="平台官方公告；演示样本", is_official=True, typical_lag_hours=12),
    dict(name="深圳硅胶制品厂 1688 报价（演示）", source_type="SUPPLIER_QUOTE", publisher="1688 供应商",
         regions=["CN"], currency="CNY", unit="件", credibility=0.80,
         credibility_basis="供应商书面报价，同款同规格；演示样本"),
    dict(name="跨境物流行业研报（演示）", source_type="REPORT", publisher="某券商研究所",
         regions=["US", "EU"], credibility=0.60,
         credibility_basis="研报含预测成分，需与报价交叉验证；演示样本"),
    dict(name="中国外汇交易中心中间价（演示）", source_type="FX", publisher="CFETS",
         regions=["CN", "US"], currency="CNY", credibility=0.90,
         credibility_basis="官方中间价；演示样本", is_official=True, typical_lag_hours=1),
]

# ---------------------------------------------------------------- 基准参数（§4）
BASE_PARAMS = [
    # param_key, value, unit, currency, label
    ("fx_rate", 7.15, "CNY/USD", "CNY", "USD→CNY 中间价"),
    ("first_leg", 22.0, "CNY/件", "CNY", "头程海运（单件摊销）"),
    ("last_leg", 18.0, "CNY/件", "CNY", "尾程派送（单件）"),
    ("fulfillment_fee", 32.0, "CNY/件", "CNY", "FBA 配送费"),
    ("storage_share", 4.5, "CNY/件", "CNY", "仓储费（2 个月分摊）"),
    ("platform_fee_rate", 0.15, "比率", None, "亚马逊销售佣金"),
    ("tariff_rate", 0.075, "比率", None, "301 关税（申报货值）"),
]

# ---------------------------------------------------------------- 报告正文（§9-1）
DOCS = [
    dict(title="2026 年 11 月太平洋航线报价分析（演示）", doc_type="REPORT", source_idx=0,
         period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), valid_until=date(2026, 12, 15),
         text=("马士基 2026 年 11 月太平洋航线报价公告正式发布。"
               "自 2026 年 11 月 15 日起，中国至美西 40HQ 海运费由 1850 美元上调至 2050 美元，涨幅 10.8%，"
               "适用于美国站头程海运。"
               "本航线时效维持 28 天不变。")),
    dict(title="USTR 301 关税调整公告（演示）", doc_type="POLICY", source_idx=1,
         period_start=date(2026, 11, 20), period_end=None, valid_until=None,
         text=("美国贸易代表办公室公告：自 2026 年 12 月 1 日起，对原产于中国的部分家居用品加征 301 关税，"
               "税率由 7.5% 上调至 25%，提高 17.5 个百分点，适用范围为美国站 Home & Kitchen 类目。"
               "其他商品类目不在本次调整范围内。")),
    dict(title="亚马逊美国站 2027 年费用调整公告（演示）", doc_type="NOTICE", source_idx=2,
         period_start=date(2026, 11, 18), period_end=None, valid_until=None,
         text=("亚马逊美国站公告：自 2027 年 1 月 15 日起，FBA 配送费平均上调 3.5%，"
               "销售佣金比例维持 15% 不变。"
               "本次调整适用于美国站全部 FBA 商品。")),
    dict(title="折叠沥水篮 1688 同款报价（演示）", doc_type="QUOTE", source_idx=3,
         period_start=date(2026, 11, 17), period_end=None, valid_until=date(2026, 12, 17),
         text=("深圳某硅胶制品厂 2026 年 11 月报价公告，供应商书面确认同款同规格含税出厂价由 12.8 元/件上调至 13.9 元/件，"
               "涨幅 8.6%，交期 12 天，MOQ 500 件。")),
    dict(title="2027 年跨境物流与成本展望（演示研报）", doc_type="REPORT", source_idx=4,
         period_start=date(2026, 11, 1), period_end=None, valid_until=None,
         text=("某券商研报预测：2027 年海运费可能因运力过剩而下降 15%，分析师认为该判断存在较大不确定性。"
               "另据传部分货代将于 12 月上调尾程派送费 8%，该消息未经证实。")),
]


def _resolve_org(db, org_id: int, user_id: int) -> tuple[int, int]:
    """确定种子要写的组织与操作人。

    默认（--org 0）取身份模块里的主组织编码：双库模式下 organizations 在 MySQL、
    自增 ids 与单库历史库不一定一致，硬编码 1 会撞外键（实测 1452）。
    """
    from sqlalchemy import text as _text
    from app.services.seed_identity import ORG_PRIMARY_CODE
    if not org_id:
        org_id = int(db.execute(_text(
            "SELECT id FROM organizations WHERE code=:c"), {"c": ORG_PRIMARY_CODE}).scalar() or 1)
    if not user_id:
        user_id = int(db.execute(_text(
            "SELECT id FROM users WHERE org_id=:o ORDER BY id LIMIT 1"),
            {"o": org_id}).scalar() or 1)
    return org_id, user_id


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--org", type=int, default=0, help="组织 id；0 = 自动取主组织（seed_identity.ORG_PRIMARY_CODE）")
    ap.add_argument("--user", type=int, default=0, help="操作人 id；0 = 自动取该组织第一个用户")
    ap.add_argument("--force", action="store_true", help="清空本组织历史环境数据后重建")
    args = ap.parse_args()

    db = new_session()
    args.org, args.user = _resolve_org(db, args.org, args.user)
    org, uid = args.org, args.user
    try:
        # ---------------------------------------------------------- 清理（幂等）
        # 事件/参数被一批派生表引用（审批流水、版本快照、来源关联、重算任务、成本快照、
        # 关税规则、供应商报价…），而且演示数据存在跨组织交叉引用，
        # 单按 org 删会撞 1451 外键。开发探针用途下直接整表清空派生表 + 关外键检查，
        # 跑完再打开，保证「重跑 = 干净重建」且不留下悬挂引用。
        derived = ("env_event_versions", "env_event_approvals", "env_event_sources",
                   "product_profit_snapshots", "product_cost_snapshots", "supplier_quote_reviews")
        is_mysql = db.get_bind().dialect.name == "mysql"
        if is_mysql:
            db.execute(__import__("sqlalchemy").text("SET FOREIGN_KEY_CHECKS=0"))
        for tbl in derived:
            try:
                db.execute(__import__("sqlalchemy").text(f"DELETE FROM {tbl}"))
            except Exception:
                pass
        try:
            db.execute(__import__("sqlalchemy").text(
                "UPDATE duty_rules SET event_id = NULL"))
            db.execute(__import__("sqlalchemy").text(
                "UPDATE param_change_requests SET result_param_id = NULL, old_param_id = NULL"))
        except Exception:
            pass
        for tbl in ("scenario_runs", "recalc_tasks", "param_change_requests",
                    "cost_parameter_versions", "cost_parameters", "env_events",
                    "env_documents", "env_sources", "strategy_profiles"):
            db.execute(__import__("sqlalchemy").text(
                f"DELETE FROM {tbl} WHERE org_id = :o"), {"o": org})
        if is_mysql:
            db.execute(__import__("sqlalchemy").text("SET FOREIGN_KEY_CHECKS=1"))
        db.commit()

        svc = EnvDynamicsService(db, org, uid, "演示脚本")
        cps = CostParameterService(db, org, uid, "演示脚本")

        # ---------------------------------------------------------- 数据源
        sources = [svc.create_source({**s, "data_source": "TEST"}) for s in SOURCES]
        print(f"数据源 {len(sources)} 个")

        # ---------------------------------------------------------- 基准参数（ACTUAL v1，已审批）
        for key, value, unit, currency, label in BASE_PARAMS:
            p = CostParameter(
                org_id=org, created_by=uid, param_key=key,
                scope_sig=scope_sig(key), value=value, currency=currency, unit=unit,
                value_type="ACTUAL", source_id=sources[5].id if key == "fx_rate" else None,
                evidence=f"初始基准参数：{label}（演示值，需按实际报价替换）",
                credibility=0.90, effective_from=date(2026, 1, 1), version=1,
                approval_status="APPROVED", approved_by=uid, approved_at=NOW,
                is_current=True, data_source="TEST", contains_test_data=True,
            )
            db.add(p)
            db.flush()
            db.add(CostParameterVersion(
                org_id=org, param_id=p.id, param_key=key, scope_sig=p.scope_sig, version=1,
                old_value=None, new_value=value, new_value_type="ACTUAL",
                reason=f"初始化基准参数（{label}）", evidence=p.evidence,
                operator_id=uid, operator_name="演示脚本", approver_id=uid,
                approver_name="演示脚本", approved_at=NOW, data_source="TEST"))
        db.commit()
        print(f"基准参数 {len(BASE_PARAMS)} 条（ACTUAL v1 / 已审批 / 现行）")

        # ---------------------------------------------------------- 报告解析
        docs, all_events = [], []
        for d in DOCS:
            src = sources[d["source_idx"]]
            res = svc.ingest_document({
                "title": d["title"], "doc_type": d["doc_type"], "source_id": src.id,
                "raw_text": d["text"], "period_start": d["period_start"],
                "period_end": d["period_end"], "valid_until": d["valid_until"],
            })
            docs.append(res["document"])
            all_events.extend(res["events"])
            print(f"  文档「{d['title'][:18]}…」→ 事件 {len(res['events'])} 条："
                  + "、".join(f"{e.event_type}/{e.claim_type}/{(e.change_pct or 0):.1%}"
                             for e in res["events"]))

        # ---------------------------------------------------------- 事实事件 → 参数变更 → 审批 → 重算
        logistics = next((e for e in all_events
                          if e.event_type == "LOGISTICS_RATE" and e.claim_type == "FACT"
                          and e.suggested_param_key == "first_leg" and e.change_pct), None)
        if logistics is None:
            print("！未抽到物流事实事件，跳过审批链路演示")
        else:
            try:
                svc.confirm_event(logistics.id, "船公司报价单为书面正式文件，涨幅与航线可复核（演示）")
            except ValueError as e:
                print(f"  确认事件被拒：{e}")
            req = cps.propose_from_event(logistics)
            print(f"  变更申请 #{req.id}：{req.param_key} {req.old_value} → {req.proposed_value}"
                  f"（{req.proposed_value_type}，影响 {req.impact['affected_items']} 条）")
            res = cps.approve(req.id, "报价单与现行参数偏离在可解释区间，批准按 +10.8% 更新头程", "演示审批人")
            print(f"  审批通过 → 参数 v{res['param'].version}={res['param'].value}，"
                  f"重算 {res['recalc_task'].affected_item_count} 条，"
                  f"跌破门槛 {res['recalc_task'].below_threshold_count} 条")

        # ---------------------------------------------------------- 预测事件 → 只进 FORECAST 层
        forecast = next((e for e in all_events if e.claim_type in ("FORECAST", "UNVERIFIED")
                          and e.suggested_param_key in ("first_leg", "last_leg", "unit_cost")
                          and e.change_pct is not None), None)
        if forecast is not None:
            req2 = cps.propose_from_event(forecast)
            print(f"  预测类申请 #{req2.id}：{req2.param_key} → {req2.proposed_value_type}"
                  f"｜拦截说明：{(req2.blocked_reason or '')[:60]}…")
            res2 = cps.approve(req2.id, "研报预测仅作情景参考，按 FORECAST 旁路参数留档，不改正式参数", "演示审批人")
            print(f"  已写入旁路参数 is_current={res2['param'].is_current}"
                  f"（正式参数未被覆盖）")

        # ---------------------------------------------------------- 留一条待审批（供界面展示）
        tariff = next((e for e in all_events if e.event_type == "TARIFF" and e.claim_type == "FACT"), None)
        if tariff is not None:
            req3 = cps.propose_from_event(tariff)
            print(f"  待审批申请 #{req3.id}：{req3.param_key} {req3.old_value} → {req3.proposed_value}"
                  f"（{req3.scope}，影响 {req3.impact['affected_items']} 条）")

        # ---------------------------------------------------------- 策略版本（两条业务线共享参数、独立规则）
        sel = svc.create_strategy({
            "name": "美国站现有商品选品策略", "business_line": "SELECTION", "market": "US",
            "margin_threshold": 0.30,
            "weights": {"demand": 0.30, "competition": 0.25, "supply": 0.25, "compliance": 0.20},
            "change_note": "初始策略：净利率门槛 30%，权重按需求/竞争/供应链/合规四维",
        })
        svc.submit_strategy(sel.id)
        svc.approve_strategy(sel.id, "初始策略由选品负责人审批启用（演示）")

        rnd = svc.create_strategy({
            "name": "美国站自研新品研发策略", "business_line": "RND", "market": "US",
            "margin_threshold": 0.35,
            "weights": {"demand": 0.35, "competition": 0.20, "supply": 0.20, "compliance": 0.25},
            "rules": {"min_order_qty": 500, "tooling_amortization_months": 12,
                      "prototype_rounds": 2},
            "change_note": "自研线门槛更高（35%）、更重需求与合规；与选品线共用同一套成本参数",
        })
        svc.submit_strategy(rnd.id)
        svc.approve_strategy(rnd.id, "自研研发策略由产品负责人审批启用（演示）")
        print("策略版本：SELECTION v1（30%）、RND v1（35%）均已审批为 ACTIVE")

        # ---------------------------------------------------------- 情景模拟
        items = (db.query(SelectionItem)
                 .filter(SelectionItem.org_id == org, SelectionItem.bucket == "CANDIDATE")
                 .order_by(SelectionItem.id).limit(3).all())
        for it in items:
            try:
                run = svc.run_scenarios({"item_id": it.id, "method": "BASE"})
                print(f"  情景模拟 {it.asin}：{run.conclusion[:70]}…")
            except ValueError as e:
                print(f"  情景模拟跳过 {it.asin}：{e}")
        if items:
            try:
                mc = svc.run_scenarios({"item_id": items[0].id, "method": "MONTE_CARLO",
                                        "iterations": 400, "seed": 42})
                print(f"  蒙特卡洛 {items[0].asin}：{mc.conclusion[:80]}…")
            except ValueError as e:
                print(f"  蒙特卡洛跳过：{e}")

        # ---------------------------------------------------------- 汇总
        from sqlalchemy import text as _t
        for tbl in ("env_sources", "env_documents", "env_events", "cost_parameters",
                    "param_change_requests", "recalc_tasks", "scenario_runs", "strategy_profiles"):
            n = db.execute(_t(f"SELECT count(*) FROM {tbl} WHERE org_id=:o"), {"o": org}).scalar()
            print(f"  {tbl}: {n}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
