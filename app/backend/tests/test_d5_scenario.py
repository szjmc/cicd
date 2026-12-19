"""D5 四情景：默认参数外置 / NORMAL→BASELINE / 事件优先 / 只模拟不改正式成本 —— 单测。"""
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from app.infrastructure.database.session import SessionLocal
from app.models.d1d7 import ScenarioProfile
from app.models.env_dynamics import CostParameter, EnvEvent, ScenarioRun
from app.models.selection_pipeline import SelectionCostModel, SelectionItem
from app.services.scenario_service import (BOOTSTRAP_DEFAULTS, SCENARIO_KEYS, ScenarioService,
                                           canonical_name)

ORG = 1
USER = 1

ASIN = "D5SCENARIOTEST"


def _make_item(db, asin=ASIN, with_model=True):
    item = SelectionItem(org_id=ORG, market="US", asin=asin, title="情景测试商品",
                         category="Home & Kitchen", fulfillment="FBA", currency="USD",
                         price=39.9, contains_test_data=True)
    db.add(item)
    db.commit()
    db.refresh(item)
    if with_model:
        db.add(SelectionCostModel(org_id=ORG, item_id=item.id, mode="FBA",
                                  selling_price=39.9, price_currency="USD", fx_rate=7.15,
                                  unit_cost=37.0, first_leg=9.0, last_leg=0.0,
                                  fulfillment_fee=5.2, storage_share=1.1, ad_reserve=0.0,
                                  platform_fee_rate=0.15, threshold=0.30,
                                  contains_test_data=True))
        db.commit()
    return item


@pytest.fixture()
def ctx():
    db = SessionLocal()
    from sqlalchemy import text as _t
    # 测试库是每会话重建的：先清掉本用例可能残留的情景/模拟数据
    db.execute(_t("DELETE FROM scenario_runs WHERE org_id=:o"), {"o": ORG})
    db.execute(_t("DELETE FROM scenario_profiles WHERE org_id=:o"), {"o": ORG})
    db.commit()
    item = _make_item(db)
    item_no_model = _make_item(db, asin="D5SCENARIONOMODEL", with_model=False)
    svc = ScenarioService(db, ORG, USER, "选品负责人")
    yield {"db": db, "item": item, "item_no_model": item_no_model, "svc": svc}
    db.rollback()
    db.execute(_t("DELETE FROM scenario_runs WHERE org_id=:o"), {"o": ORG})
    db.execute(_t("DELETE FROM scenario_profiles WHERE org_id=:o"), {"o": ORG})
    db.execute(_t("DELETE FROM env_events WHERE object_name LIKE '%D5情景%'"))
    for it in (item, item_no_model):
        db.execute(_t("DELETE FROM selection_cost_models WHERE item_id=:i"), {"i": it.id})
        db.execute(_t("DELETE FROM selection_items WHERE id=:i"), {"i": it.id})
    db.commit()
    db.close()


def _event(db, *, state="ACTUAL", approval="APPROVED", pct=0.25, key="tariff_rate",
           name="D5情景：美国厨房小家电关税 25%"):
    ev = EnvEvent(org_id=ORG, event_type="TARIFF", object_name=name,
                  event_state=state, event_approval_status=approval,
                  suggested_param_key=key, change_pct=pct, impact_level="HIGH",
                  apply_markets=["US"], contains_test_data=True, data_source="TEST")
    db.add(ev)
    db.commit()
    db.refresh(ev)
    return ev


# ------------------------------------------------------------------ 配置
def test_defaults_seeded_and_idempotent(ctx):
    svc = ctx["svc"]
    first = svc.ensure_defaults()
    assert first["created"] == ["OPTIMISTIC", "BASELINE", "PESSIMISTIC", "EXTREME"]
    second = svc.ensure_defaults()
    assert second["created"] == [], "第二次初始化不得重复写版本"
    rows = ctx["db"].query(ScenarioProfile).filter( ScenarioProfile.org_id == ORG).all()
    assert len(rows) == 4 and all(r.version == 1 for r in rows)


def test_baseline_is_all_zero(ctx):
    profs = ctx["svc"].profiles()
    assert set(profs) == {"OPTIMISTIC", "BASELINE", "PESSIMISTIC", "EXTREME"}
    assert all(abs(v) < 1e-9 for k, v in profs["BASELINE"]["params"].items() if k in SCENARIO_KEYS)
    assert profs["PESSIMISTIC"]["params"]["tariff_pct"] > 0


def test_normal_maps_to_baseline(ctx):
    assert canonical_name("NORMAL") == "BASELINE"
    assert canonical_name("normal") == "BASELINE"
    out = ctx["svc"].set_params("NORMAL", {}, reason="兼容老名称：NORMAL 即 BASELINE")
    assert out["name"] == "BASELINE" and out["version"] == 2
    assert set(ctx["svc"].profiles()) == {"OPTIMISTIC", "BASELINE", "PESSIMISTIC", "EXTREME"}


def test_baseline_must_stay_zero(ctx):
    with pytest.raises(ValueError):
        ctx["svc"].set_params("BASELINE", {"tariff_pct": 0.2}, reason="错把事件写进基准")


def test_unknown_key_and_out_of_range_rejected(ctx):
    with pytest.raises(ValueError):
        ctx["svc"].set_params("PESSIMISTIC", {"moon_phase_pct": 0.1}, reason="未知键")
    with pytest.raises(ValueError):
        ctx["svc"].set_params("PESSIMISTIC", {"tariff_pct": 9.0}, reason="超出区间")
    with pytest.raises(ValueError):
        ctx["svc"].set_params("PESSIMISTIC", {"tariff_pct": 0.1}, reason="  ")


def test_version_history_and_superseded(ctx):
    db, svc = ctx["db"], ctx["svc"]
    svc.set_params("PESSIMISTIC", {"tariff_pct": 0.18}, reason="重估悲观关税")
    svc.set_params("PESSIMISTIC", {"tariff_pct": 0.22}, reason="再上调")
    rows = svc.history(name="PESSIMISTIC")
    assert [r.version for r in rows] == [3, 2, 1]
    assert rows[0].status == "ACTIVE" and rows[1].status == "SUPERSEDED"
    active = db.query(ScenarioProfile).filter(
        ScenarioProfile.org_id == ORG, ScenarioProfile.name == "PESSIMISTIC",
        ScenarioProfile.status == "ACTIVE").all()
    assert len(active) == 1, "同一情景只能有一个 ACTIVE 版本"
    assert float(active[0].params["tariff_pct"]) == pytest.approx(0.22)


def test_effective_date_picks_matching_version(ctx):
    svc = ctx["svc"]
    future = date.today() + timedelta(days=30)
    svc.set_params("EXTREME", {"tariff_pct": 0.5}, reason="未来生效的更严关税",
                   effective_date=future)
    now_params = svc.profiles()["EXTREME"]["params"]
    future_params = svc.profiles(as_of=future + timedelta(days=1))["EXTREME"]["params"]
    assert now_params["tariff_pct"] == pytest.approx(BOOTSTRAP_DEFAULTS["EXTREME"]["tariff_pct"])
    assert future_params["tariff_pct"] == pytest.approx(0.5)


# ------------------------------------------------------------------ 模拟
def test_simulate_returns_four_scenarios_with_required_fields(ctx):
    out = ctx["svc"].simulate({"item_id": ctx["item"].id})
    assert set(out["scenarios"]) == {"OPTIMISTIC", "BASELINE", "PESSIMISTIC", "EXTREME"}
    required = {"total_cost", "net_profit", "net_margin", "vs_baseline", "risk_level",
                "recommendation", "assumptions"}
    for name, row in out["scenarios"].items():
        assert required <= set(row), f"{name} 缺字段 {required - set(row)}"
        assert row["net_margin"] is not None and row["total_cost"] is not None
        assert row["risk_level"] in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
        assert row["recommendation"]
    assert out["scenarios"]["BASELINE"]["vs_baseline"]["cost_delta"] == pytest.approx(0)
    assert out["value_type"] == "SIMULATED"


def test_scenarios_ordered_optimistic_best_extreme_worst(ctx):
    rows = ctx["svc"].simulate({"item_id": ctx["item"].id})["scenarios"]
    m = {k: rows[k]["net_margin"] for k in rows}
    assert m["OPTIMISTIC"] > m["BASELINE"] > m["PESSIMISTIC"] > m["EXTREME"]
    c = {k: rows[k]["total_cost"] for k in rows}
    assert c["EXTREME"] > c["PESSIMISTIC"] > c["BASELINE"] > c["OPTIMISTIC"]
    assert rows["EXTREME"]["vs_baseline"]["margin_delta"] < 0


def test_user_override_only_affects_that_scenario(ctx):
    out = ctx["svc"].simulate({"item_id": ctx["item"].id,
                               "overrides": {"PESSIMISTIC": {"tariff_pct": 0.60}}})
    assert out["assumptions"]["overrides"] == [{"scenario": "PESSIMISTIC", "key": "tariff_pct",
                                                "value": 0.6}]
    assert out["scenarios"]["PESSIMISTIC"]["assumptions"]["关税变化"] == "+60.0%"
    assert out["scenarios"]["BASELINE"]["assumptions"]["关税变化"] == "+0.0%"
    unknown = out["scenarios"]["PESSIMISTIC"]["assumption_sources"]["tariff_pct"]
    assert unknown == "user_override"


def test_approved_event_overrides_default(ctx):
    db = ctx["db"]
    ev = _event(db, pct=0.25)
    out = ctx["svc"].simulate({"item_id": ctx["item"].id, "source_event_ids": [ev.id]})
    applied = out["assumptions"]["events_applied"]
    assert applied and applied[0]["precedence"] == "EVENT_OVERRIDE"
    assert applied[0]["value"] == pytest.approx(0.25)
    for name in ("BASELINE", "PESSIMISTIC", "EXTREME"):
        assert out["scenarios"][name]["assumptions"]["关税变化"] == "+25.0%", \
            "具体政策事件必须覆盖通用默认假设（基准也是 25%）"
        assert f"event#{ev.id}" in out["scenarios"][name]["assumption_sources"]["tariff_pct"]


def test_unapproved_event_is_skipped_not_guessed(ctx):
    db = ctx["db"]
    ev = _event(db, state="PENDING_VERIFICATION", approval="PENDING_APPROVAL", pct=0.25)
    out = ctx["svc"].simulate({"item_id": ctx["item"].id, "source_event_ids": [ev.id]})
    assert out["assumptions"]["events_applied"] == []
    skipped = out["assumptions"]["events_skipped"]
    assert skipped and "不进入情景假设" in skipped[0]["why"]
    assert out["scenarios"]["PESSIMISTIC"]["assumptions"]["关税变化"] == "+10.0%", \
        "未审批事件不得改变假设（回到配置默认值）"


def test_simulation_never_touches_formal_cost(ctx):
    db = ctx["db"]
    before_params = db.query(CostParameter).count()
    before_snaps = db.execute(text("SELECT count(*) FROM product_cost_snapshots")).scalar()
    before_tasks = db.execute(text("SELECT count(*) FROM recalc_tasks")).scalar()
    ctx["svc"].simulate({"item_id": ctx["item"].id})
    db.expire_all()
    assert db.query(CostParameter).count() == before_params
    assert db.execute(text("SELECT count(*) FROM product_cost_snapshots")).scalar() == before_snaps
    assert db.execute(text("SELECT count(*) FROM recalc_tasks")).scalar() == before_tasks
    run = db.query(ScenarioRun).filter(ScenarioRun.org_id == ORG).first()
    assert run.value_type == "SIMULATED"
    assert run.assumptions["scenario_profiles"], "必须留参数快照（用了哪一版情景配置）"


def test_missing_cost_model_is_error_not_zero(ctx):
    with pytest.raises(ValueError):
        ctx["svc"].simulate({"item_id": ctx["item_no_model"].id})
    with pytest.raises(LookupError):
        ctx["svc"].simulate({"item_id": 99999999})


def test_batch_simulation_reports_failures_and_reselection(ctx):
    out = ctx["svc"].simulate_batch({"item_ids": [ctx["item"].id,
                                                  ctx["item_no_model"].id, 99999999]})
    s = out["summary"]
    assert s["requested"] == 3 and s["done"] == 1 and s["failed"] == 2
    assert {f["item_id"] for f in s["failures"]} == {ctx["item_no_model"].id, 99999999}
    assert "below_threshold_extreme" in s and "needs_reselection" in s
    assert len(out["items"]) == 1
