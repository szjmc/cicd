"""D4 供应商报价：标准化 / 偏离分级 / 超 40% 拦截 / 审核才改成本 —— 单测。"""
import pytest

from app.infrastructure.database.session import SessionLocal
from app.models.d1d7 import SupplierQuoteHistory, SupplierQuoteReview
from app.models.env_dynamics import CostParameter, ParamChangeRequest, StrategyProfile
from app.models.selection_pipeline import SelectionCostModel, SelectionItem
from app.services.quote_service import QuoteService
from app.services import strategy_config

ORG = 1
USER = 1

BASE = {
    "spec": "304 不锈钢", "material": "不锈钢", "dimensions": "20×10×5cm",
    "weight_kg": 0.8, "set_pieces": 1, "purchase_qty": 100, "moq": 50,
    "price_unit": "件", "currency": "CNY", "tax_included": False,
    "freight_included": False,
}


@pytest.fixture()
def ctx():
    db = SessionLocal()
    item = SelectionItem(org_id=ORG, market="US", asin="D4QUOTETEST", title="报价测试商品",
                         category="Home & Kitchen", currency="USD", contains_test_data=True)
    db.add(item)
    db.commit()
    db.refresh(item)
    model = SelectionCostModel(org_id=ORG, item_id=item.id, mode="FBA", selling_price=39.9,
                               price_currency="USD", fx_rate=7.15, unit_cost=37.0,
                               first_leg=9.0, last_leg=0.0, fulfillment_fee=5.2,
                               storage_share=1.1, ad_reserve=0.0, platform_fee_rate=0.15,
                               threshold=0.30, contains_test_data=True)
    db.add(model)
    db.commit()
    svc = QuoteService(db, ORG, USER, "采购负责人")
    from app.models import Supplier
    supplier = db.query(Supplier).filter(Supplier.org_id == ORG).first()
    yield {"db": db, "item": item, "svc": svc,
           "supplier_id": supplier.id if supplier else None}
    # 按外键依赖顺序清理本用例产生的数据（不碰其它用例/演示数据）
    db.rollback()
    from sqlalchemy import text
    quotes = db.query(SupplierQuoteHistory).filter(
        SupplierQuoteHistory.item_id == item.id).all()
    qids = [q.id for q in quotes]
    if qids:
        db.execute(text("UPDATE supplier_quote_reviews SET applied_param_id=NULL, "
                        "recalc_task_id=NULL WHERE quote_id = ANY(:ids)"), {"ids": qids})
        db.execute(text("DELETE FROM supplier_quote_reviews WHERE quote_id = ANY(:ids)"),
                   {"ids": qids})
        db.execute(text("DELETE FROM supplier_quote_history WHERE id = ANY(:ids)"),
                   {"ids": qids})
    db.execute(text(
        "UPDATE supplier_quote_reviews SET recalc_task_id=NULL WHERE recalc_task_id IN "
        "(SELECT id FROM recalc_tasks WHERE trigger_request_id IN "
        "(SELECT id FROM param_change_requests WHERE scope_sig LIKE '%D4QUOTETEST%'))"))
    db.execute(text("DELETE FROM recalc_tasks WHERE trigger_request_id IN "
                    "(SELECT id FROM param_change_requests WHERE scope_sig LIKE '%D4QUOTETEST%')"))
    db.execute(text("UPDATE param_change_requests SET result_param_id=NULL, old_param_id=NULL "
                    "WHERE scope_sig LIKE '%D4QUOTETEST%'"))
    db.execute(text("DELETE FROM cost_parameter_versions WHERE param_id IN "
                    "(SELECT id FROM cost_parameters WHERE asin='D4QUOTETEST')"))
    db.execute(text("DELETE FROM param_change_requests WHERE scope_sig LIKE '%D4QUOTETEST%'"))
    db.execute(text("UPDATE supplier_quote_reviews SET applied_param_id=NULL "
                    "WHERE applied_param_id IN (SELECT id FROM cost_parameters "
                    "WHERE asin='D4QUOTETEST')"))
    db.execute(text("DELETE FROM cost_parameters WHERE asin='D4QUOTETEST'"))
    db.execute(text("DELETE FROM strategy_profiles WHERE org_id=:o AND change_note LIKE '%阈值调整%'"),
               {"o": ORG})
    # 统一重算引擎现在会写成本/利润快照（外键指向 selection_items，须先删）
    db.execute(text("DELETE FROM product_profit_snapshots WHERE item_id=:i"), {"i": item.id})
    db.execute(text("DELETE FROM product_cost_snapshots WHERE item_id=:i"), {"i": item.id})
    db.execute(text("DELETE FROM selection_cost_models WHERE item_id=:i"), {"i": item.id})
    db.execute(text("DELETE FROM selection_items WHERE id=:i"), {"i": item.id})
    db.commit()
    db.close()


def _submit(ctx, amount, **kw):
    payload = {**BASE, "item_id": ctx["item"].id, "quote_amount": amount,
               "supplier_id": kw.pop("supplier_id", ctx["supplier_id"]),
               "supplier_name": kw.pop("supplier_name", "演示供应商"), **kw}
    return ctx["svc"].submit(payload)


# ---------------------------------------------------------------- 标准化
def test_normalize_requires_all_thirteen_fields():
    db = SessionLocal()
    try:
        svc = QuoteService(db, ORG, USER)
        norm = svc.normalize({"quote_amount": 10, "currency": "CNY"})
        assert norm["comparable"] is False
        assert "币种" not in str(norm["missing_fields"])   # 币种给了
        assert set(norm["missing_fields"]) >= {"spec", "material", "dimensions", "set_pieces"}
        assert "是否含税未知" in norm["incomparable_reason"]
    finally:
        db.close()


def test_normalize_divides_by_set_pieces_and_converts_currency():
    db = SessionLocal()
    try:
        svc = QuoteService(db, ORG, USER)
        norm = svc.normalize({**BASE, "quote_amount": 72.0, "set_pieces": 2,
                              "currency": "USD"}, fx_to_cny=7.2)
        # 72 USD / 2 套 = 36 USD/件 × 7.2 = 259.2 CNY
        assert norm["comparable"] is True
        assert float(norm["normalized_unit_price"]) == pytest.approx(259.2)
        assert norm["normalization"]["formula"]
    finally:
        db.close()


def test_normalize_subtracts_included_freight():
    db = SessionLocal()
    try:
        svc = QuoteService(db, ORG, USER)
        norm = svc.normalize({**BASE, "quote_amount": 50.0, "currency": "CNY",
                              "freight_included": True, "freight_per_unit": 6.0})
        assert float(norm["normalized_unit_price"]) == pytest.approx(44.0)
    finally:
        db.close()


def test_missing_fx_makes_quote_incomparable(ctx):
    out = _submit(ctx, 5.0, currency="USD")
    assert out["normalization"]["comparable"] is False       # 没给汇率
    assert out["deviation"]["needs_manual_check"] is True
    assert out["can_confirm"] is False


# ---------------------------------------------------------------- 偏离分级
def test_first_quote_has_no_fake_deviation(ctx):
    out = _submit(ctx, 37.0)
    assert out["baseline"] is None
    assert out["deviation"]["deviation_rate"] is None
    assert out["deviation"]["needs_manual_check"] is True
    assert "转人工核实" in out["deviation"]["note"]


def test_levels_by_threshold(ctx):
    """基准始终是「上一条报价」，因此每档按相对上一档的涨幅设计。"""
    _submit(ctx, 37.0)                              # 首次无基准
    cases = [(38.0, "NORMAL"),      # 相对 37 → +2.7%
             (42.55, "NOTICE"),     # 相对 38 → +12.0%
             (53.19, "WATCH"),      # 相对 42.55 → +25.0%
             (77.13, "BLOCK")]      # 相对 53.19 → +45.0%
    prev = 37.0
    for amount, expect in cases:
        out = _submit(ctx, amount)
        dev = abs(out["deviation"]["deviation_rate"])
        if expect == "NORMAL":
            assert dev < 0.10, (amount, dev)
        elif expect == "NOTICE":
            assert 0.10 <= dev < 0.20, (amount, dev)
        elif expect == "WATCH":
            assert 0.20 <= dev < 0.40, (amount, dev)
        else:
            assert dev >= 0.40, (amount, dev)
        assert out["deviation"]["level"] == expect, (amount, out["deviation"], prev)
        prev = amount
    assert out["deviation"]["thresholds"]["block"] == 0.40


def test_block_requires_reason_before_approval(ctx):
    _submit(ctx, 37.0)
    out = _submit(ctx, 60.0)                 # +62%
    review_id = out["review"].id
    assert out["deviation"]["can_confirm"] is False
    with pytest.raises(ValueError):
        ctx["svc"].decide(review_id, result="APPROVED", reviewer_note="ok")
    with pytest.raises(ValueError):
        ctx["svc"].decide(review_id, result="APPROVED", reason_code="MATERIAL_UP")  # 缺文字说明
    with pytest.raises(ValueError):
        ctx["svc"].decide(review_id, result="APPROVED", reason_code="NOT_A_CODE",
                          reason_note="说明")
    res = ctx["svc"].decide(review_id, result="APPROVED", reason_code="MATERIAL_UP",
                            reason_note="304 不锈钢现货价上涨 30%，供应商提供采购凭证")
    assert res["applied"] is True
    assert res["param"] is not None and res["param"].param_key == "unit_cost"
    assert res["param"].asin == "D4QUOTETEST"          # 按 ASIN 限定，不影响同类
    assert res["recalc_task"] is not None


def test_reject_keeps_cost_unchanged(ctx):
    _submit(ctx, 37.0)
    out = _submit(ctx, 60.0)
    before = (ctx["db"].query(CostParameter)
              .filter(CostParameter.asin == "D4QUOTETEST").count())
    res = ctx["svc"].decide(out["review"].id, result="REJECTED", reviewer_note="价格不实")
    after = (ctx["db"].query(CostParameter)
             .filter(CostParameter.asin == "D4QUOTETEST").count())
    assert res["applied"] is False and before == after
    assert "保持不变" in res["message"]


def test_original_quote_never_overwritten(ctx):
    a = _submit(ctx, 37.0)
    b = _submit(ctx, 55.0)
    rows = ctx["svc"].quotes(item_id=ctx["item"].id)
    assert len(rows) == 2
    first = ctx["db"].get(SupplierQuoteHistory, a["quote"].id)
    assert float(first.quote_amount) == 37.0           # 第一条报价原样保留
    assert first.raw_payload["quote_amount"] == 37.0
    assert b["review"].baseline_quote_id == first.id


def test_zero_baseline_goes_manual(ctx):
    first = _submit(ctx, 0.0)
    assert first["deviation"]["level"] == "BLOCK"
    assert first["deviation"]["needs_manual_check"] is True
    second = _submit(ctx, 30.0)
    # 基准为 0 → 不算偏离率，转人工
    assert second["deviation"]["deviation_rate"] is None
    assert second["can_confirm"] is False


# ---------------------------------------------------------------- 阈值配置化
def test_thresholds_come_from_strategy_config(ctx):
    db = ctx["db"]
    before = strategy_config.thresholds_for_quote(db, ORG)
    assert before["block"] == 0.40 and before["applied"] == ["GLOBAL"]
    strategy_config.set_thresholds(db, ORG, "quote",
                                   {"notice": 0.05, "watch": 0.15, "block": 0.35},
                                   reason="演示：报价波动大，收紧阈值", user_id=USER)
    after = strategy_config.thresholds_for_quote(db, ORG)
    assert after["block"] == 0.35 and after["notice"] == 0.05
    # 阈值改了以后，同一偏离幅度会被判成更高的等级
    _submit(ctx, 37.0)
    out = _submit(ctx, 51.0)          # +37.8% → 旧阈值 WATCH，新阈值 BLOCK
    assert out["deviation"]["level"] == "BLOCK"
    res = strategy_config.set_thresholds(db, ORG, "quote", {"notice": 0.10, "watch": 0.20,
                                                            "block": 0.40},
                                         reason="恢复默认", user_id=USER)
    assert res["before"]["block"] == 0.35 and res["after"]["block"] == 0.40


def test_threshold_change_requires_reason(ctx):
    with pytest.raises(ValueError):
        strategy_config.set_thresholds(ctx["db"], ORG, "quote", {"block": 0.3}, reason="")
    with pytest.raises(ValueError):
        strategy_config.set_thresholds(ctx["db"], ORG, "unknown", {"x": 1}, reason="x")


def test_category_threshold_can_be_stricter(ctx):
    db = ctx["db"]
    strategy_config.set_thresholds(db, ORG, "quote",
                                   {"by_category": {"Home & Kitchen": {"block": 0.20}}},
                                   reason="厨房类目竞争激烈，收紧", user_id=USER)
    th = strategy_config.thresholds_for_quote(db, ORG, category="Home & Kitchen")
    assert th["block"] == 0.20 and "category:Home & Kitchen" in th["applied"]
