"""D7 汇率：方向与有效性、波动分级、分币种重算、去重与幂等 —— 单测。"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from app.infrastructure.database.session import SessionLocal
from app.models.d1d7 import ExchangeRateHistory
from app.models.selection_pipeline import SelectionCostModel, SelectionItem
from app.services.fx_service import (FxService, classify_band, rate_dict, to_param_rate)
from app.services import strategy_config

ORG = 1
USER = 1


def _purge(db):
    """按外键依赖顺序清理本用例的数据（测试商品/快照/重算任务/汇率）。"""
    ids = [r[0] for r in db.execute(text(
        "SELECT id FROM selection_items WHERE asin LIKE 'D7FXTEST%'")).all()]
    for i in ids:
        db.execute(text("DELETE FROM product_profit_snapshots WHERE item_id=:i"), {"i": i})
        db.execute(text("DELETE FROM product_cost_snapshots WHERE item_id=:i"), {"i": i})
        db.execute(text("DELETE FROM supplier_quote_reviews WHERE item_id=:i"), {"i": i})
        db.execute(text("DELETE FROM supplier_quote_history WHERE item_id=:i"), {"i": i})
        db.execute(text("DELETE FROM scenario_runs WHERE item_id=:i"), {"i": i})
        db.execute(text("DELETE FROM product_amortization_records WHERE item_id=:i"), {"i": i})
        db.execute(text("DELETE FROM rd_projects WHERE linked_item_id=:i"), {"i": i})
        db.execute(text("DELETE FROM duty_calculations WHERE item_id=:i"), {"i": i})
        db.execute(text("DELETE FROM product_customs_profiles WHERE item_id=:i"), {"i": i})
        db.execute(text("DELETE FROM selection_cost_models WHERE item_id=:i"), {"i": i})
        db.execute(text("DELETE FROM selection_items WHERE id=:i"), {"i": i})
    db.execute(text("DELETE FROM recalc_tasks WHERE event_key LIKE 'FX_CHANGED%'"))
    db.execute(text("DELETE FROM exchange_rate_history WHERE org_id=:o"), {"o": ORG})
    db.commit()


@pytest.fixture()
def ctx():
    db = SessionLocal()
    _purge(db)
    item = SelectionItem(org_id=ORG, market="US", asin="D7FXTEST", title="汇率测试商品",
                         category="Home & Kitchen", fulfillment="FBA", currency="USD",
                         price=39.9, contains_test_data=True)
    db.add(item)
    db.commit()
    db.refresh(item)
    db.add(SelectionCostModel(org_id=ORG, item_id=item.id, mode="FBA", selling_price=39.9,
                              price_currency="USD", fx_rate=7.15, unit_cost=37.0,
                              first_leg=9.0, last_leg=0.0, fulfillment_fee=5.2,
                              storage_share=1.1, ad_reserve=0.0, platform_fee_rate=0.15,
                              threshold=0.30, contains_test_data=True))
    db.commit()
    svc = FxService(db, ORG, USER, "财务负责人")
    yield {"db": db, "svc": svc, "item": item}
    db.rollback()
    _purge(db)
    db.close()


def _rec(svc, rate, *, base="USD", quote="CNY", collected=None, source="MANUAL", **kw):
    payload = {"base_ccy": base, "quote_ccy": quote, "rate": rate, "source": source}
    if collected:
        payload["collected_at"] = collected
    payload.update(kw)
    return svc.record(payload)


# ------------------------------------------------------------------ 写入与校验
def test_record_direction_and_fields(ctx):
    out = _rec(ctx["svc"], 7.20)
    row = out["rate"]
    assert row.base_ccy == "USD" and row.quote_ccy == "CNY" and float(row.rate) == 7.2
    assert row.status == "VALID" and row.source == "MANUAL" and row.rate_type == "SPOT"
    assert row.collected_at is not None and row.effective_at is not None
    d = rate_dict(row)
    assert d["direction"] == "1 USD = 7.2 CNY", "方向必须显式写清楚"


def test_invalid_inputs_rejected(ctx):
    svc = ctx["svc"]
    for bad in ({"base_ccy": "USD", "quote_ccy": "CNY", "rate": 0},
                {"base_ccy": "USD", "quote_ccy": "USD", "rate": 7},
                {"base_ccy": "US", "quote_ccy": "CNY", "rate": 7},
                {"base_ccy": "USD", "quote_ccy": "CNY", "rate": 7, "source": "GUESS"}):
        with pytest.raises(ValueError):
            svc.record(bad)


def test_dedupe_same_value_in_window(ctx):
    db, svc = ctx["db"], ctx["svc"]
    first = _rec(svc, 7.20)
    second = _rec(svc, 7.20)
    assert second["dedupe"] is True and first["dedupe"] is False
    assert db.query(ExchangeRateHistory).filter(ExchangeRateHistory.org_id == ORG).count() == 1


def test_inverted_direction_marked_suspect(ctx):
    svc = ctx["svc"]
    _rec(svc, 7.20)
    out = _rec(svc, 0.1389)                      # 明显是把方向写反了
    assert out["rate"].status == "SUSPECT"
    assert "方向" in (out["rate"].status_note or "")
    assert out["action"] == "REVIEW"


def test_outlier_marked_suspect(ctx):
    svc = ctx["svc"]
    _rec(svc, 7.00)
    out = _rec(svc, 8.30)                        # +18.6% 单笔异常
    assert out["rate"].status == "SUSPECT"
    assert "异常" in (out["rate"].status_note or "")


# ------------------------------------------------------------------ 分级
def test_band_classification_against_configured_thresholds(ctx):
    db, svc = ctx["db"], ctx["svc"]
    th = strategy_config.thresholds_for_fx(db, ORG)
    assert th["alert"] == 0.01 and th["notice"] == 0.02
    assert th["recalc"] == 0.03 and th["high_risk"] == 0.05
    assert classify_band(0.005, th)[0] == "RECORD"
    assert classify_band(0.015, th)[0] == "NOTICE"
    assert classify_band(0.025, th)[0] == "SIMULATE"
    assert classify_band(0.04, th)[0] == "RECALC"
    assert classify_band(0.06, th)[0] == "MANUAL_REVIEW"
    assert classify_band(None, th)[0] == "RECORD"


def test_band_from_real_records(ctx):
    svc = ctx["svc"]
    _rec(svc, 7.00)
    assert _rec(svc, 7.07)["band"] == "RECORD"        # +1.0%
    assert _rec(svc, 7.21)["band"] == "NOTICE"        # +2.0% (vs 7.07)
    assert _rec(svc, 7.39)["band"] == "SIMULATE"      # +2.5%
    assert _rec(svc, 7.69)["band"] == "RECALC"        # +4.1%


def test_per_currency_threshold_override(ctx):
    db, svc = ctx["db"], ctx["svc"]
    strategy_config.set_thresholds(db, ORG, "fx",
                                   {"by_currency": {"USD/CNY": {"recalc": 0.025}}},
                                   reason="USD/CNY 波动加剧，收紧重算线")
    th = strategy_config.thresholds_for_fx(db, ORG, pair="USD/CNY")
    assert th["recalc"] == 0.025 and "pair:USD/CNY" in th["applied"]
    _rec(svc, 7.00)
    # 2.5% 在默认口径属 SIMULATE，收紧后应变成 RECALC
    assert _rec(svc, 7.185)["band"] == "RECALC"      # +2.64%：默认口径是 SIMULATE
    db.query(__import__("app.models.env_dynamics", fromlist=["StrategyProfile"]).StrategyProfile) \
        .filter_by(org_id=ORG).delete()
    db.commit()


# ------------------------------------------------------------------ 查询与有效性
def test_latest_skips_suspect_and_marks_stale(ctx):
    svc = ctx["svc"]
    old = datetime.now(timezone.utc) - timedelta(hours=48)
    _rec(svc, 7.00, collected=old)
    _rec(svc, 0.14, collected=old + timedelta(hours=1))     # 方向错 → SUSPECT
    latest = svc.latest("USD", "CNY")
    assert latest["rate"] == pytest.approx(7.00), "可疑汇率不得当选最新"
    assert latest["status"] == "STALE" and "未更新" in (latest["note"] or "")


def test_latest_missing_returns_none(ctx):
    out = ctx["svc"].latest("EUR", "JPY")
    assert out["rate"] is None and out["status"] == "MISSING"


def test_convert_uses_inverse_path(ctx):
    svc = ctx["svc"]
    _rec(svc, 7.20)
    out = svc.convert(72.0, "CNY", "USD")
    assert out["amount"] == pytest.approx(10.0) and "取倒数" in out["path"]
    assert svc.convert(10, "USD", "JPY")["amount"] is None, "缺币种对不猜"


def test_param_rate_direction_helper():
    assert to_param_rate("USD", "CNY", 7.2)[0] == pytest.approx(7.2)
    assert to_param_rate("CNY", "USD", 0.1389)[0] == pytest.approx(7.1994, rel=1e-4)
    assert to_param_rate("EUR", "CNY", 7.8)[0] is None


# ------------------------------------------------------------------ 分币种影响
def test_impact_is_split_not_blanket(ctx):
    svc = ctx["svc"]
    _rec(svc, 7.15)
    out = svc.impact(item_ids=[ctx["item"].id], new_rate=7.50)
    assert out["ok"] is True
    row = out["items"][0]
    comp = row["components"]
    assert comp["purchase"]["affected"] is True and comp["purchase"]["ccy"] == "CNY"
    assert comp["platform_fee"]["affected"] is False, "平台佣金以 USD 计价，不随汇率变"
    assert comp["supplier_quote"]["affected"] is False
    # CNY 项：付款更多 USD；平台佣金不动
    # CNY 计价的成本在人民币走弱时折成更少 USD → 总成本下降
    assert row["split_delta_usd"] < 0
    assert row["blanket_differs"] is True, "只乘总成本的口径必须与分币种结果不同"


def test_impact_missing_rate_no_guess(ctx):
    out = ctx["svc"].impact(item_ids=[ctx["item"].id], new_rate=7.5)
    assert out["ok"] is False and "不猜" in out["note"]


# ------------------------------------------------------------------ 重算与幂等
def test_recalc_for_small_move_does_nothing(ctx):
    svc = ctx["svc"]
    _rec(svc, 7.00)
    out = _rec(svc, 7.05)                                   # +0.7%
    res = svc.recalc(rate_id=out["rate"].id)
    assert res["action"] == "NONE" and res["ok"] is True
    assert "只记录" in res["note"]


def test_recalc_band_triggers_actual_task_and_is_idempotent(ctx):
    db, svc = ctx["db"], ctx["svc"]
    _rec(svc, 7.00)
    out = _rec(svc, 7.30)                                   # +4.29% → RECALC
    assert out["band"] == "RECALC"
    res = svc.recalc(rate_id=out["rate"].id)
    assert res["action"] == "RECALC" and res["ok"] is True
    task_id = res["recalc_task_id"]
    task = db.get(__import__("app.models.env_dynamics",
                             fromlist=["RecalcTask"]).RecalcTask, task_id)
    assert task.status == "SUCCESS" and task.mode == "ACTUAL"
    assert any(p.get("param_key") == "fx_rate" for p in (task.param_versions or []))
    snap = db.execute(__import__("sqlalchemy", fromlist=["text"]).text(
        "SELECT total_cost, breakdown FROM product_cost_snapshots "
        "WHERE item_id=:i ORDER BY id DESC LIMIT 1"), {"i": ctx["item"].id}).first()
    assert snap is not None and float(snap[0]) > 0
    # 同一汇率再触发：不新建任务
    again = svc.recalc(rate_id=out["rate"].id)
    assert again["idempotency_hit"] is True and again["recalc_task_id"] == task_id
    assert db.query(__import__("app.models.env_dynamics",
                               fromlist=["RecalcTask"]).RecalcTask).filter_by(
        event_key=task.event_key).count() == 1


def test_high_risk_requires_review_before_recalc(ctx):
    db, svc = ctx["db"], ctx["svc"]
    _rec(svc, 7.00)
    out = _rec(svc, 7.42)                                   # +6% → MANUAL_REVIEW
    assert out["band"] == "MANUAL_REVIEW"
    res = svc.recalc(rate_id=out["rate"].id)
    assert res["action"] == "REVIEW" and res["ok"] is False
    # 复核通过后才允许重算
    svc.review(out["rate"].id, result="APPROVED", note="已核对央行中间价")
    res2 = svc.recalc(rate_id=out["rate"].id)
    assert res2["action"] == "RECALC" and res2["ok"] is True


def test_engine_downgrades_when_rate_suspect(ctx):
    db, svc = ctx["db"], ctx["svc"]
    _rec(svc, 7.00)
    suspect = _rec(svc, 9.50)["rate"]                       # +35.7% → SUSPECT
    from app.services.recalc_engine import RecalcEngine
    eng = RecalcEngine(db, ORG, USER, "财务负责人")
    ok, why = eng._actual_allowed("FX_CHANGED", suspect.id)
    assert ok is False and ("SUSPECT" in why or "复核" in why)


def test_review_reject_excludes_rate(ctx):
    svc = ctx["svc"]
    _rec(svc, 7.00)
    bad = _rec(svc, 8.30)["rate"]
    svc.review(bad.id, result="REJECTED", note="报价源错误，已废弃")
    assert svc.rate(bad.id).status == "REJECTED"
    assert svc.latest("USD", "CNY")["rate"] == pytest.approx(7.00)
    with pytest.raises(ValueError):
        svc.review(bad.id, result="REJECTED", note=" ")


# ------------------------------------------------------------------ 取数与导入
def test_fetch_from_api_with_stub_provider(ctx):
    svc = ctx["svc"]
    stub = lambda url, timeout: {"provider": "stub-fx", "result": "success",   # noqa: E731
                                 "time_last_update_utc": "Wed, 19 Nov 2026 00:00:00 +0000",
                                 "rates": {"CNY": 7.18, "EUR": 0.92, "JPY": 151.2}}
    out = svc.fetch_from_api(fetcher=stub,
                             pairs=[("USD", "CNY"), ("EUR", "USD"), ("USD", "GBP")])
    assert out["ok"] is True and out["saved"] >= 1
    saved = {i["pair"]: i for i in out["items"]}
    assert saved["USD/CNY"]["status"] == "VALID"
    assert any(s["pair"] == "USD/GBP" for s in out["skipped"]), "行情源没有的币种要如实跳过"
    row = svc.rates(base="USD", quote="CNY")[0]
    assert row.source == "API_PROVIDER" and row.contains_test_data is False
    assert row.raw_payload.get("provider") == "stub-fx"


def test_fetch_same_provider_update_not_duplicated(ctx):
    """行情源同一发布时点、同值 → 重复轮询不刷重复行。"""
    svc, db = ctx["svc"], ctx["db"]
    payload = {"result": "success", "provider": "stub", "base_code": "USD",
               "time_last_update_utc": "Thu, 19 Nov 2026 00:00:00 +0000",
               "rates": {"USD": 1, "CNY": 7.1}}
    for _ in range(3):
        out = svc.fetch_from_api(pairs=[("USD", "CNY")], fetcher=lambda url, timeout=10: payload)
        assert out["ok"] is True
    assert db.query(ExchangeRateHistory).filter(
        ExchangeRateHistory.org_id == ORG, ExchangeRateHistory.source == "API_PROVIDER").count() == 1
    # 新一轮发布（时间戳变化）才落新行
    payload2 = {**payload, "time_last_update_utc": "Fri, 20 Nov 2026 00:00:00 +0000",
                "rates": {"USD": 1, "CNY": 7.12}}
    out2 = svc.fetch_from_api(pairs=[("USD", "CNY")], fetcher=lambda url, timeout=10: payload2)
    assert out2["saved"] == 1
    assert db.query(ExchangeRateHistory).filter(
        ExchangeRateHistory.org_id == ORG, ExchangeRateHistory.source == "API_PROVIDER").count() == 2


def test_fetch_failure_writes_nothing(ctx):
    db, svc = ctx["db"], ctx["svc"]

    def boom(url, timeout):
        raise RuntimeError("network down")

    out = svc.fetch_from_api(fetcher=boom)
    assert out["ok"] is False and out["saved"] == 0
    assert "不写任何数据" in out["note"]
    assert db.query(ExchangeRateHistory).filter(ExchangeRateHistory.org_id == ORG).count() == 0


def test_import_batch_reports_failures(ctx):
    svc = ctx["svc"]
    out = svc.import_batch([
        {"base_ccy": "USD", "quote_ccy": "CNY", "rate": 7.15, "source": "SCRIPT_IMPORT"},
        {"base_ccy": "USD", "quote_ccy": "CNY", "rate": 7.15, "source": "SCRIPT_IMPORT"},
        {"base_ccy": "USD", "quote_ccy": "CNY", "rate": 0},
    ])
    assert out["imported"] == 1 and out["deduped"] == 1 and out["failed"] == 1
    assert "不能" in out["failures"][0]["why"] or ">" in out["failures"][0]["why"]


def test_alerts_skip_record_band(ctx):
    svc = ctx["svc"]
    _rec(svc, 7.00)
    _rec(svc, 7.03)          # +0.43% → RECORD，不进告警
    _rec(svc, 7.20)          # +2.4% → SIMULATE，进告警
    alerts = svc.alerts()
    assert alerts and all(a["band"] != "RECORD" for a in alerts)
    assert alerts[0]["band"] in ("SIMULATE", "RECALC", "MANUAL_REVIEW")
