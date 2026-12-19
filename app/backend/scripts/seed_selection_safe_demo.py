"""非破坏性选品演示数据：仅为空模块添加标记明确的模拟数据，不删除用户数据。

仅供开发/演示环境。默认定位主组织；真实经营应使用可追溯的实际数据。
用法：python -m scripts.seed_selection_safe_demo [--org 1] [--user 1]
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone

from app.agents.product_selection.calculators import ProfitInput, calculate_profit, calculate_score
from app.agents.product_selection.pricing import CostInput, compute_cost
from app.infrastructure.database.session import new_session
from app.models.selection import (ProductResearchProfile, ProductResearchSource,
                                  ProductSelectionResult, ProductWeeklyFact)
from app.models.selection_pipeline import (SelectionCostModel, SelectionItem,
                                           SelectionQuestion, SelectionRiskCheck, SelectionRun)
from scripts.seed_selection import _resolve_org

DEMO_NAME = "演示任务：选品流程示例（模拟数据）"


def seed(db, org_id: int, user_id: int) -> dict:
    """不删除、不覆盖；仅当当前组织对应模块无数据时创建示例。"""
    created_profiles = created_items = 0
    if not db.query(ProductResearchProfile.id).filter_by(org_id=org_id).first():
        examples = [
            ("【演示】便携收纳盒", "家居", 40, 1200, 0.25, 80, 12),
            ("【演示】桌面理线器", "办公", 25, 750, 0.45, 65, 14),
            ("【演示】旅行洗漱包", "旅行", 15, 600, 0.65, 45, None),
        ]
        for name, category, qty, revenue, competition, trend, unit_cost in examples:
            p = ProductResearchProfile(org_id=org_id, name=name, category=category,
                target_platform="演示平台", target_market="US", data_source="MOCK",
                notes="模拟研究数据，不代表真实市场或销售", status="SCREENED", created_by=user_id)
            db.add(p); db.flush()
            db.add(ProductResearchSource(org_id=org_id, profile_id=p.id, source_type="MOCK",
                source_name="演示成本来源（非真实报价）", payload={"unit_cost": unit_cost} if unit_cost is not None else {},
                created_by=user_id))
            for weeks in range(3):
                dt = datetime.now(timezone.utc) - timedelta(days=7 * (2 - weeks))
                db.add(ProductWeeklyFact(org_id=org_id, profile_id=p.id, week_start=dt,
                    net_sales_qty=qty, net_revenue=revenue, competition_index=competition,
                    trend_score=trend, currency="CNY", data_source="MOCK", created_by=user_id))
            profit = calculate_profit(ProfitInput(net_revenue=revenue*3, unit_cost=unit_cost,
                                                 units_sold=qty*3, currency="CNY"))
            score = calculate_score(net_sales_qty=qty*3, net_revenue=revenue*3,
                competition_index=competition, trend_score=trend, gross_margin=profit["gross_margin"])
            rec = "REVIEW" if unit_cost is None and score["recommendation"] == "PRODUCE" else score["recommendation"]
            db.add(ProductSelectionResult(org_id=org_id, profile_id=p.id,
                total_score=score["total_score"], score_breakdown=score["breakdown"],
                competition_score=score["breakdown"]["competition"]["score"] or 0,
                profit_score=score["breakdown"]["profit"]["score"] or 0,
                trend_score=score["breakdown"]["market_trend"]["score"] or 0,
                estimated_cost=profit["total_cost"], estimated_profit=profit["operating_profit"],
                currency="CNY", recommendation=rec, has_unknown_cost=unit_cost is None, created_by=user_id))
            created_profiles += 1
    if not db.query(SelectionRun.id).filter_by(org_id=org_id).first() and not db.query(SelectionItem.id).filter_by(org_id=org_id).first():
        now = datetime.now(timezone.utc)
        run = SelectionRun(org_id=org_id, name=DEMO_NAME, market="US", category="ALL",
            criteria={"market":"US", "category":"ALL", "price_min":20, "price_max":35,
                      "fulfillment":["FBM"], "monthly_bought_min":300},
            margin_threshold=0.30, status="COMPLETED", funnel={"collected":5}, total_scanned=5,
            collected_at=now, finished_at=now, data_source="TEST", contains_test_data=True,
            notes="模拟数据，仅供熟悉功能；价格、销量区间、成本与风险均非真实事实。", created_by=user_id)
        db.add(run); db.flush()
        examples = [
            ("DEMO000001", "【演示】便携收纳盒", "家居", 29.9, "CANDIDATE", 18),
            ("DEMO000002", "【演示】桌面理线器", "办公", 24.9, "CANDIDATE", 15),
            ("DEMO000003", "【演示】旅行洗漱包", "旅行", 26.9, "PENDING", None),
            ("DEMO000004", "【演示】折叠餐具盒", "家居", 23.9, "PENDING", None),
            ("DEMO000005", "【演示】小型收纳篮", "家居", 20.9, "EXCLUDED", 100),
        ]
        for asin, title, category, price, bucket, unit in examples:
            item = SelectionItem(org_id=org_id, run_id=run.id, market="US", asin=asin,
                title=title, brand="演示品牌", category=category, listing_date=date.today(),
                price=price, currency="USD", fulfillment="FBM", monthly_bought_text="演示：300+",
                monthly_bought_low=300, monthly_bought_high=None, variant_confirmed=True,
                source="TEST", data_source="TEST", contains_test_data=True,
                test_fields=["price", "monthly_bought_low", "unit_cost", "first_leg", "last_leg", "risk"],
                stage="REVIEW" if bucket == "CANDIDATE" else "PROFIT", bucket=bucket,
                uncertainty_reason="演示：成本尚未确认" if bucket == "PENDING" else None,
                exclude_code="LOW_MARGIN" if bucket == "EXCLUDED" else None,
                exclude_reason="演示：测算未达到利润门槛" if bucket == "EXCLUDED" else None,
                created_by=user_id)
            db.add(item); db.flush()
            inp = CostInput(mode="FBM", selling_price=price, fx_rate=7.0, unit_cost=unit,
                first_leg=10, last_leg=15, platform_fee_rate=.15, ad_plan="NONE",
                contains_test_data=True, test_fields=item.test_fields)
            cost = compute_cost(inp)
            db.add(SelectionCostModel(org_id=org_id, item_id=item.id, mode="FBM", selling_price=price,
                price_currency="USD", fx_rate=7, fx_source="演示汇率（非实际汇率）", fx_at=now,
                unit_cost=unit, first_leg=10, last_leg=15, ad_reserve=0, platform_fee_rate=.15,
                total_cost=cost["total_cost"], margin=cost["margin"], threshold=.30,
                passes_threshold=cost["passes_threshold"], missing_inputs=cost["missing_inputs"],
                contains_test_data=True, test_fields=item.test_fields, note="演示测算，非实际报价", created_by=user_id))
            if bucket == "CANDIDATE":
                db.add(SelectionRiskCheck(org_id=org_id, item_id=item.id, check_type="TRADEMARK",
                    source="演示风险记录", similarity_level="NONE", conclusion="CLEAR",
                    note="模拟结果，不构成真实检索或法律意见", created_by=user_id))
            if bucket == "PENDING":
                db.add(SelectionQuestion(org_id=org_id, item_id=item.id, stage="PROFIT",
                    code="COST_UNVERIFIED", question="【演示】实际拿货成本尚未确认",
                    required_info="补充真实报价与规格", status="OPEN", created_by=user_id))
            created_items += 1
    db.commit()
    return {"org_id": org_id, "profiles_created": created_profiles, "items_created": created_items}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--org", type=int, default=0)
    parser.add_argument("--user", type=int, default=0)
    args = parser.parse_args()
    db = new_session()
    try:
        org, user = _resolve_org(db, args.org, args.user)
        print(seed(db, org, user))
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
