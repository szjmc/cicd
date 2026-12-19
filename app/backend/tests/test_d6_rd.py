"""D6 研发一次性成本摊销：两种方式 / 不除零 / 不重复摊销 / 变更与终止 —— 单测。"""
from datetime import date

import pytest
from sqlalchemy import text

from app.infrastructure.database.session import SessionLocal
from app.models.d1d7 import (ProductAmortizationRecord, ProductRdCostItem, RdProject)
from app.models.selection_pipeline import SelectionCostModel, SelectionItem
from app.services.rd_service import RD_COST_TYPES, RdService

ORG = 1
USER = 1
CODE = "RD6TEST"


@pytest.fixture()
def ctx():
    db = SessionLocal()
    db.execute(text("DELETE FROM product_amortization_records WHERE org_id=:o"), {"o": ORG})
    db.execute(text("DELETE FROM product_rd_cost_items WHERE org_id=:o"), {"o": ORG})
    db.execute(text("DELETE FROM rd_projects WHERE org_id=:o"), {"o": ORG})
    db.commit()
    item = SelectionItem(org_id=ORG, market="US", asin="RD6TESTITEM", title="研发摊销测试商品",
                         category="Home & Kitchen", fulfillment="FBA", currency="USD",
                         price=49.9, contains_test_data=True)
    db.add(item)
    db.commit()
    db.refresh(item)
    db.add(SelectionCostModel(org_id=ORG, item_id=item.id, mode="FBA", selling_price=49.9,
                              price_currency="USD", fx_rate=7.15, unit_cost=42.0,
                              first_leg=9.0, last_leg=0.0, fulfillment_fee=5.4,
                              storage_share=1.2, ad_reserve=0.0, platform_fee_rate=0.15,
                              threshold=0.30, contains_test_data=True))
    db.commit()
    svc = RdService(db, ORG, USER, "财务负责人")
    yield {"db": db, "svc": svc, "item": item}
    db.rollback()
    db.execute(text("DELETE FROM product_amortization_records WHERE org_id=:o"), {"o": ORG})
    db.execute(text("DELETE FROM product_rd_cost_items WHERE org_id=:o"), {"o": ORG})
    db.execute(text("DELETE FROM rd_projects WHERE org_id=:o"), {"o": ORG})
    db.execute(text("DELETE FROM product_profit_snapshots WHERE item_id=:i"), {"i": item.id})
    db.execute(text("DELETE FROM product_cost_snapshots WHERE item_id=:i"), {"i": item.id})
    db.execute(text("DELETE FROM selection_cost_models WHERE item_id=:i"), {"i": item.id})
    db.execute(text("DELETE FROM selection_items WHERE id=:i"), {"i": item.id})
    db.commit()
    db.close()


def _project(svc, **kw):
    payload = {"project_code": kw.pop("code", CODE), "name": "自研厨房小电项目",
               "expected_monthly_sales": kw.pop("monthly_sales", 500),
               "planned_first_batch_qty": kw.pop("first_batch", 1000),
               "currency": "CNY", **kw}
    return svc.create_project(payload)


# ------------------------------------------------------------------ 项目与成本项
def test_project_code_unique(ctx):
    svc = ctx["svc"]
    _project(svc)
    with pytest.raises(ValueError):
        _project(svc)
    with pytest.raises(ValueError):
        svc.create_project({"project_code": "", "name": "无编号"})


def test_nine_cost_types_and_amount_required(ctx):
    svc = ctx["svc"]
    proj = _project(svc)
    assert len(RD_COST_TYPES) == 9
    for ctype in RD_COST_TYPES:
        svc.add_cost_item(proj.id, {"cost_type": ctype, "amount": 1000})
    assert len(svc.cost_items(proj.id)) == 9
    with pytest.raises(ValueError):
        svc.add_cost_item(proj.id, {"cost_type": "MOON_ROCK", "amount": 1})
    with pytest.raises(ValueError):
        svc.add_cost_item(proj.id, {"cost_type": "MOLD", "amount": 0})


def test_voided_cost_item_excluded(ctx):
    svc = ctx["svc"]
    proj = _project(svc)
    a = svc.add_cost_item(proj.id, {"cost_type": "MOLD", "amount": 120000,
                                    "amortization_mode": "FIRST_BATCH",
                                    "first_batch_qty": 1000})
    svc.add_cost_item(proj.id, {"cost_type": "DESIGN", "amount": 30000})
    svc.void_cost_item(a.id, reason="模具退单")
    out = svc.amortize(proj.id)
    assert out["total_one_time_cost"] == pytest.approx(30000)
    assert all(r.cost_item_id != a.id for r in out["items"])


# ------------------------------------------------------------------ 两种摊销方式
def test_first_batch_amortization(ctx):
    svc = ctx["svc"]
    proj = _project(svc)
    svc.add_cost_item(proj.id, {"cost_type": "MOLD", "amount": 120000,
                                "amortization_mode": "FIRST_BATCH", "first_batch_qty": 1000})
    out = svc.amortize(proj.id)
    row = out["items"][0]
    assert row.mode == "FIRST_BATCH" and row.period_key == "BATCH-1"
    assert row.unit_amortized_cost == pytest.approx(120.0)
    assert row.amortized_amount == pytest.approx(120000)
    assert row.remaining_amount == pytest.approx(0)
    assert row.status == "OK"


def test_first_batch_without_qty_does_not_divide(ctx):
    svc = ctx["svc"]
    proj = _project(svc, first_batch=None)
    svc.add_cost_item(proj.id, {"cost_type": "MOLD", "amount": 120000,
                                "amortization_mode": "FIRST_BATCH"})
    out = svc.amortize(proj.id)
    assert out["items"] == []
    assert out["skipped"][0]["status"] == "UNKNOWN_BASE"
    assert "不除零" in out["skipped"][0]["why"]


def test_lifecycle_amortization_default_12_months(ctx):
    svc = ctx["svc"]
    proj = _project(svc)
    svc.add_cost_item(proj.id, {"cost_type": "DESIGN", "amount": 240000})
    out = svc.amortize(proj.id, as_of=date(2026, 11, 15))
    row = out["items"][0]
    assert row.mode == "LIFECYCLE" and row.period_key == "2026-11"
    assert row.months_used == 12 and out["default_months"] == 12
    assert row.amortized_amount == pytest.approx(20000)      # 240000 / 12
    assert row.unit_amortized_cost == pytest.approx(40.0)    # 20000 / 500 月销
    assert row.remaining_amount == pytest.approx(220000)


def test_lifecycle_missing_monthly_sales_gives_no_unit_cost(ctx):
    svc = ctx["svc"]
    proj = _project(svc, monthly_sales=None)
    svc.add_cost_item(proj.id, {"cost_type": "DESIGN", "amount": 240000})
    out = svc.amortize(proj.id)
    row = out["items"][0]
    assert row.months_used == 12
    assert row.amortized_amount == pytest.approx(20000)
    assert row.unit_amortized_cost is None, "月销缺失不得除零"
    assert row.status == "NO_SALES"
    assert any(s["status"] == "NO_SALES" for s in out["skipped"])


def test_zero_monthly_sales_not_divided(ctx):
    svc = ctx["svc"]
    proj = _project(svc, monthly_sales=0)
    svc.add_cost_item(proj.id, {"cost_type": "TEST", "amount": 12000})
    row = svc.amortize(proj.id)["items"][0]
    assert row.unit_amortized_cost is None and row.status == "NO_SALES"


# ------------------------------------------------------------------ 幂等与累计
def test_same_period_is_not_double_amortized(ctx):
    db, svc = ctx["db"], ctx["svc"]
    proj = _project(svc)
    svc.add_cost_item(proj.id, {"cost_type": "DESIGN", "amount": 240000})
    first = svc.amortize(proj.id, as_of=date(2026, 11, 5))
    second = svc.amortize(proj.id, as_of=date(2026, 11, 20))
    assert first["items"][0].id == second["items"][0].id, "同期必须复用同一条记录"
    rows = db.query(ProductAmortizationRecord).filter(
        ProductAmortizationRecord.project_id == proj.id).all()
    assert len(rows) == 1, "同一成本项同一期只能有一条记录"
    assert rows[0].revision == 2
    assert float(rows[0].amortized_amount) == pytest.approx(20000), "重复计算不得叠加金额"
    assert float(rows[0].cumulative_amount) == pytest.approx(20000)


def test_cross_month_cumulative_and_remaining(ctx):
    svc = ctx["svc"]
    proj = _project(svc)
    svc.add_cost_item(proj.id, {"cost_type": "DESIGN", "amount": 240000})
    oct_row = svc.amortize(proj.id, as_of=date(2026, 10, 5))["items"][0]
    nov_row = svc.amortize(proj.id, as_of=date(2026, 11, 5))["items"][0]
    assert {oct_row.period_key, nov_row.period_key} == {"2026-10", "2026-11"}
    assert oct_row.cumulative_amount == pytest.approx(20000)
    assert nov_row.cumulative_amount == pytest.approx(40000)
    assert nov_row.remaining_amount == pytest.approx(200000)
    # 累计已摊 = 所有期次之和，与补算顺序无关（倒序补算 10 月，两条都是 40000）
    svc.amortize(proj.id, as_of=date(2026, 10, 6))
    rows = {r.period_key: r for r in svc.records(project_id=proj.id)}
    assert {k: float(v.cumulative_amount) for k, v in rows.items()} == {
        "2026-10": 40000.0, "2026-11": 40000.0}


def test_never_over_amortized(ctx):
    svc = ctx["svc"]
    proj = _project(svc, monthly_sales=500)
    svc.add_cost_item(proj.id, {"cost_type": "TEST", "amount": 10000,
                                "amortization_months": 2})
    # 连续算三期：第 3 期应停在「已摊完」，不超摊
    for m in (10, 11, 12):
        svc.amortize(proj.id, as_of=date(2026, m, 5))
    rows = svc.records(project_id=proj.id)
    total = sum(float(r.amortized_amount or 0) for r in rows)
    assert total == pytest.approx(10000), "累计摊销不得超过总额"
    assert any(r.status == "FROZEN" for r in rows)


# ------------------------------------------------------------------ 变更与终止
def test_sales_change_only_affects_current_and_after(ctx):
    svc = ctx["svc"]
    proj = _project(svc)
    svc.add_cost_item(proj.id, {"cost_type": "DESIGN", "amount": 240000})
    nov = svc.amortize(proj.id, as_of=date(2026, 11, 5))["items"][0]
    assert nov.unit_amortized_cost == pytest.approx(40.0)
    svc.update_project(proj.id, {"expected_monthly_sales": 250})
    nov2 = svc.amortize(proj.id, as_of=date(2026, 11, 6))["items"][0]
    assert nov2.unit_amortized_cost == pytest.approx(80.0), "月销减半 → 单件摊销翻倍"
    assert nov2.cumulative_amount == pytest.approx(20000), "已摊金额不回溯"
    assert nov2.revision == 2


def test_cost_increase_keeps_amortized_and_resets_remaining(ctx):
    svc = ctx["svc"]
    proj = _project(svc)
    c = svc.add_cost_item(proj.id, {"cost_type": "DESIGN", "amount": 120000})
    svc.amortize(proj.id, as_of=date(2026, 11, 5))
    c.amount = 240000
    ctx["db"].commit()
    row = svc.amortize(proj.id, as_of=date(2026, 12, 5))["items"][0]
    # 11 月按旧总额摊 10000（120000/12），12 月按新总额摊 20000（240000/12）
    assert row.amortized_amount == pytest.approx(20000)
    assert row.cumulative_amount == pytest.approx(30000), "已摊金额不回溯，只按新总额重算余额"
    assert row.remaining_amount == pytest.approx(210000)


def test_terminate_does_not_overwrite_history(ctx):
    """终止后再算同一期，不得把原先的真实摊销额覆盖成 0。"""
    svc = ctx["svc"]
    proj = _project(svc)
    c = svc.add_cost_item(proj.id, {"cost_type": "MOLD", "amount": 60000,
                                    "amortization_mode": "FIRST_BATCH",
                                    "first_batch_qty": 1000})
    svc.amortize(proj.id)
    before = svc.records(project_id=proj.id, cost_item_id=c.id)[0]
    assert float(before.amortized_amount) == pytest.approx(60000)
    svc.terminate(proj.id, reason="合规不通过")
    svc.amortize(proj.id)
    after = svc.records(project_id=proj.id, cost_item_id=c.id)[0]
    assert after.id == before.id
    assert float(after.amortized_amount) == pytest.approx(60000), "历史摊销额不得被清零"
    assert float(after.cumulative_amount) == pytest.approx(60000)
    assert float(after.remaining_amount) == pytest.approx(0)
    assert after.status == "FROZEN"


def test_terminated_project_freezes_remaining(ctx):
    svc = ctx["svc"]
    proj = _project(svc)
    svc.add_cost_item(proj.id, {"cost_type": "DESIGN", "amount": 240000})
    svc.amortize(proj.id, as_of=date(2026, 11, 5))
    svc.terminate(proj.id, reason="平台合规不通过，项目停售")
    out = svc.amortize(proj.id, as_of=date(2026, 12, 5))
    row = out["items"][0]
    assert row.status == "FROZEN"
    assert row.amortized_amount == 0
    assert float(row.remaining_amount) == pytest.approx(220000), "未摊余额必须保留并冻结"
    assert "停售" in row.note or "终止" in row.note
    assert out["project_status"] == "TERMINATED"
    with pytest.raises(ValueError):
        svc.terminate(proj.id, reason="  ")


# ------------------------------------------------------------------ 对外口径
def test_unit_cost_for_item_and_summary(ctx):
    svc = ctx["svc"]
    proj = _project(svc, linked_item_id=ctx["item"].id)
    svc.add_cost_item(proj.id, {"cost_type": "DESIGN", "amount": 240000})   # 40/件
    svc.add_cost_item(proj.id, {"cost_type": "MOLD", "amount": 60000,
                                "amortization_mode": "FIRST_BATCH",
                                "first_batch_qty": 1000})                   # 60/件
    svc.amortize(proj.id, as_of=date(2026, 11, 5))
    out = svc.unit_cost_for_item(ctx["item"].id)
    assert out["status"] == "OK" and out["project_id"] == proj.id
    assert out["unit_cost_cny"] == pytest.approx(100.0), "40 + 60 = 100 CNY/件"
    summary = svc.summary(proj.id)
    assert len(summary["items"]) == 2
    assert summary["total_one_time_cost"] == pytest.approx(300000)
    assert summary["items_missing_unit_cost"] == []


def test_missing_monthly_sales_makes_total_null_not_zero(ctx):
    svc = ctx["svc"]
    proj = _project(svc, monthly_sales=None, linked_item_id=ctx["item"].id)
    svc.add_cost_item(proj.id, {"cost_type": "DESIGN", "amount": 240000})
    svc.amortize(proj.id)
    out = svc.unit_cost_for_item(ctx["item"].id)
    assert out["unit_cost_cny"] is None, "缺月销时合计不得按 0 汇总"
    assert out["status"] == "INCOMPLETE" and out["missing"]
    assert svc.unit_cost_for_item(999999)["status"] == "NO_PROJECT"


def test_snapshot_includes_amortized_rd_cost(ctx):
    """重算快照必须把研发摊销折进单件成本（CNY→售价币种），并在 breakdown 留痕。"""
    from app.agents.product_selection.pricing import CostInput, compute_cost
    from app.models.env_dynamics import RecalcTask
    from app.services.recalc_engine import RecalcEngine

    db, svc, item = ctx["db"], ctx["svc"], ctx["item"]
    proj = _project(svc, monthly_sales=500, linked_item_id=item.id)
    svc.add_cost_item(proj.id, {"cost_type": "DESIGN", "amount": 240000})   # 40 CNY/件
    svc.amortize(proj.id, as_of=date(2026, 11, 5))

    inputs = CostInput(mode="FBA", selling_price=49.9, price_currency="USD", fx_rate=7.15,
                       unit_cost=42.0, first_leg=9.0, last_leg=0.0, fulfillment_fee=5.4,
                       storage_share=1.2, ad_reserve=0.0, ad_plan="NONE",
                       platform_fee_rate=0.15, threshold=0.30)
    res = compute_cost(inputs)
    task = RecalcTask(org_id=ORG, trigger_type="TEST", mode="ACTUAL", status="RUNNING",
                      reason="D6 单测", data_source="TEST")
    db.add(task)
    db.commit()
    eng = RecalcEngine(db, ORG, 1, "财务负责人")
    snap = eng._write_cost_snapshot(item, task, inputs, res, None)
    db.commit()
    expected = round(40.0 / 7.15, 6)
    assert float(snap.amortized_rd_cost) == pytest.approx(expected, rel=1e-6)
    assert float(snap.total_cost) == pytest.approx(res["total_cost"] + expected, rel=1e-6)
    rd = snap.breakdown["rd_amortization"]
    assert rd["included_in_total"] is True and rd["currency"] == "USD"
    assert "CNY" in rd["note"]
    db.execute(text("DELETE FROM product_profit_snapshots WHERE item_id=:i"), {"i": item.id})
    db.execute(text("DELETE FROM product_cost_snapshots WHERE item_id=:i"), {"i": item.id})
    db.execute(text("DELETE FROM recalc_tasks WHERE id=:i"), {"i": task.id})
    db.commit()


def test_snapshot_does_not_guess_when_monthly_sales_missing(ctx):
    from app.agents.product_selection.pricing import CostInput, compute_cost
    from app.models.env_dynamics import RecalcTask
    from app.services.recalc_engine import RecalcEngine

    db, svc, item = ctx["db"], ctx["svc"], ctx["item"]
    proj = _project(svc, monthly_sales=None, linked_item_id=item.id)
    svc.add_cost_item(proj.id, {"cost_type": "DESIGN", "amount": 240000})
    svc.amortize(proj.id)
    inputs = CostInput(mode="FBA", selling_price=49.9, price_currency="USD", fx_rate=7.15,
                       unit_cost=42.0, first_leg=9.0, last_leg=0.0, fulfillment_fee=5.4,
                       storage_share=1.2, ad_reserve=0.0, ad_plan="NONE",
                       platform_fee_rate=0.15, threshold=0.30)
    res = compute_cost(inputs)
    task = RecalcTask(org_id=ORG, trigger_type="TEST", mode="ACTUAL", status="RUNNING",
                      reason="D6 单测", data_source="TEST")
    db.add(task)
    db.commit()
    snap = RecalcEngine(db, ORG, 1, "财务负责人")._write_cost_snapshot(item, task, inputs, res, None)
    db.commit()
    assert snap.amortized_rd_cost is None, "缺月销不得按 0 摊入成本"
    assert float(snap.total_cost) == pytest.approx(res["total_cost"], rel=1e-9)
    assert snap.breakdown["rd_amortization"]["included_in_total"] is False
    db.execute(text("DELETE FROM product_profit_snapshots WHERE item_id=:i"), {"i": item.id})
    db.execute(text("DELETE FROM product_cost_snapshots WHERE item_id=:i"), {"i": item.id})
    db.execute(text("DELETE FROM recalc_tasks WHERE id=:i"), {"i": task.id})
    db.commit()
