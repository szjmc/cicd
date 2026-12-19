from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.agents.product_selection.research_assessment import assess_profile
from app.api.v1.product_selection import FactIn


def _source(source_id, dimension, payload, *, source_type="INTERNAL", fetched_at=None,
            reference="https://example.test/evidence"):
    return SimpleNamespace(
        id=source_id, source_type=source_type, source_name=f"Evidence {source_id}",
        reference=reference, fetched_at=fetched_at or datetime.now(timezone.utc),
        confidence=0.9, payload={"dimension": dimension, **payload},
    )


def _profile():
    return SimpleNamespace(id=7, name="Self-developed item", category="Home", target_platform="Amazon",
                           target_market="US", data_source="INTERNAL")


def test_missing_and_test_evidence_remain_unknown_by_default():
    fact = SimpleNamespace(
        id=11, week_start=datetime(2026, 11, 2, tzinfo=timezone.utc), net_sales_qty=20,
        net_revenue=400, gross_profit=None, competition_index=None, trend_score=None,
        currency="USD", data_source="ARENA-DEMO-ALL-MODULES-V1",
    )
    source = _source(13, "supplier", {"supplier_quotes": [{"platform": "1688"}]}, source_type="MOCK")

    assessment = assess_profile(_profile(), [fact], [source])

    assert assessment["data_quality"]["excluded_test_fact_count"] == 1
    assert assessment["data_quality"]["excluded_test_source_count"] == 1
    assert assessment["dimensions"]["market_demand"]["status"] == "NO_EVIDENCE"
    assert assessment["dimensions"]["supplier"]["status"] == "NO_EVIDENCE"
    assert assessment["decision_gate"]["final_decision"] == "NOT_MADE"


def test_supplier_threshold_counts_1688_result_rows_not_supplier_names():
    quotes = [
        {"platform": "1688", "supplier_name": "Same Supplier", "url": f"https://detail.1688.com/offer/{i}",
         "unit_price": 12 + i, "currency": "CNY", "spec": "size A", "set_pieces": 1,
         "price_condition": "MOQ 10; freight excluded", "moq": 10, "lead_time_days": 14,
         "operator_verification": {"source_verified": True, "specification_verified": True,
                                    "piece_count_verified": True, "transaction_terms_verified": True}}
        for i in range(3)
    ]
    source = _source(21, "supplier", {"platform": "1688", "supplier_quotes": quotes})

    assessment = assess_profile(_profile(), [], [source])
    supplier = assessment["dimensions"]["supplier"]

    assert supplier["status"] == "VERIFIED_1688_SAMPLE_READY"
    assert supplier["evidence"]["1688_result_count"] == 3
    assert supplier["evidence"]["named_supplier_count"] == 1
    assert len(supplier["evidence"]["1688_results"]) == 3
    assert all(row["cost_eligible"] is False for row in supplier["evidence"]["1688_results"])
    assert assessment["decision_gate"]["final_decision"] == "NOT_MADE"


def test_two_1688_rows_are_disclosed_as_insufficient_without_fabrication():
    source = _source(22, "supplier", {"supplier_quotes": [
        {"platform": "1688", "supplier_name": "A", "unit_price": 3.0, "currency": "CNY"},
        {"platform": "1688", "supplier_name": "A", "unit_price": 4.0, "currency": "CNY"},
    ]})

    supplier = assess_profile(_profile(), [], [source])["dimensions"]["supplier"]

    assert supplier["status"] == "INSUFFICIENT_1688_RESULTS"
    assert supplier["evidence"]["1688_result_count"] == 2
    assert supplier["evidence"]["1688_results"][0]["unit_price"] == 3.0
    assert "至少 3 条 1688 结果（当前 2 条）" in supplier["missing_fields"]


def test_dynamic_cost_keeps_missing_inputs_unknown_and_requires_freshness_policy():
    now = datetime.now(timezone.utc)
    source = _source(31, "dynamic_cost", {
        "cost_as_of": now.isoformat(), "validity_days": 30,
        "fx_as_of": now.isoformat(), "fx_validity_days": 2,
        "cost_model": {
            "mode": "FBA", "selling_price": 30, "price_currency": "USD",
            "cost_currency": "CNY", "fx_rate": 7, "unit_cost": 35,
            "first_leg": 8, "fulfillment_fee": 5, "storage_share": 0.4,
            "platform_fee_rate": 0.15, "ad_plan": "NONE",
        },
    })

    cost = assess_profile(_profile(), [], [source])["dimensions"]["dynamic_cost"]
    assert cost["status"] == "COMPLETE"
    assert cost["evidence"]["current_decision_usable"] is True
    assert cost["evidence"]["calculation"]["margin"] is not None

    stale = _source(32, "dynamic_cost", {
        "cost_as_of": (now - timedelta(days=60)).isoformat(), "validity_days": 30,
        "fx_as_of": now.isoformat(), "fx_validity_days": 2,
        "cost_model": {
            "mode": "FBA", "selling_price": 30, "price_currency": "USD",
            "cost_currency": "CNY", "fx_rate": 7, "unit_cost": 35,
            "first_leg": 8, "fulfillment_fee": 5, "storage_share": 0.4,
            "platform_fee_rate": 0.15, "ad_plan": "NONE",
        },
    })
    stale_cost = assess_profile(_profile(), [], [stale])["dimensions"]["dynamic_cost"]
    assert stale_cost["status"] == "STALE"
    assert stale_cost["evidence"]["current_decision_usable"] is False

    incomplete = _source(33, "dynamic_cost", {
        "cost_as_of": now.isoformat(), "validity_days": 30,
        "fx_as_of": now.isoformat(), "fx_validity_days": 2,
        "cost_model": {"mode": "FBA", "selling_price": 30, "price_currency": "USD",
                       "cost_currency": "CNY", "fx_rate": 7, "unit_cost": 35},
    })
    incomplete_cost = assess_profile(_profile(), [], [incomplete])["dimensions"]["dynamic_cost"]
    assert incomplete_cost["status"] == "INCOMPLETE"
    assert incomplete_cost["evidence"]["calculation"]["margin"] is None
    assert incomplete_cost["missing_fields"]


def test_embedded_test_rows_are_excluded_per_row_and_opt_in_is_development_only():
    demand = _source(41, "market_demand", {"demand_observations": [
        {"metric": "monthly_search_volume", "value": 1200, "unit": "searches/month",
         "period": "2026-10", "geography": "US"},
        {"metric": "monthly_search_volume", "value": 999999, "unit": "searches/month",
         "period": "2026-10", "geography": "US", "contains_test_data": "true"},
    ]})
    competition = _source(42, "competition", {"competitors": [
        {"asin": "B0REAL001", "title": "Observed product", "price": 19.99, "currency": "USD"},
        {"asin": "B0DEMO001", "title": "Simulated product", "price": 0.01,
         "currency": "USD", "test_marker": "DEMO"},
    ]})
    supplier = _source(43, "supplier", {"supplier_quotes": [
        {"platform": "1688", "supplier_name": "Same Factory", "unit_price": 10, "currency": "CNY"},
        {"platform": "1688", "supplier_name": "Same Factory", "unit_price": 11, "currency": "CNY"},
        {"platform": "1688", "supplier_name": "Mock Factory", "unit_price": 0.01,
         "currency": "CNY", "contains_test_data": True},
    ]})
    risk = _source(44, "product_risk", {"risk_checks": [
        {"type": "trademark", "conclusion": "RISK", "source": "Mock registry",
         "searched_at": "2026-11-01T00:00:00Z", "query_terms": ["DEMO"],
         "test_fields": ["conclusion"]},
    ]})

    safe = assess_profile(_profile(), [], [demand, competition, supplier, risk])
    assert safe["data_quality"]["excluded_test_evidence_row_count"] == 4
    assert safe["data_quality"]["test_data_included_count"] == 0
    assert safe["dimensions"]["market_demand"]["evidence"]["source_observation_count"] == 1
    assert safe["dimensions"]["competition"]["evidence"]["competitor_sample_count"] == 1
    assert safe["dimensions"]["supplier"]["evidence"]["1688_result_count"] == 2
    assert safe["dimensions"]["product_risk"]["status"] != "RISK_FLAG"

    included = assess_profile(_profile(), [], [demand, competition, supplier, risk],
                              include_test_data="true")
    assert included["data_quality"]["included_test_evidence_row_count"] == 4
    assert included["data_quality"]["test_data_included_count"] == 4
    assert included["dimensions"]["market_demand"]["evidence"]["source_observation_count"] == 2
    assert included["dimensions"]["competition"]["evidence"]["competitor_sample_count"] == 2
    assert included["dimensions"]["supplier"]["evidence"]["1688_result_count"] == 3
    assert included["dimensions"]["product_risk"]["status"] == "RISK_FLAG"
    assert included["decision_gate"]["status"] == "TEST_DATA_INCLUDED_HUMAN_REVIEW_ONLY"


def test_unvalued_demand_and_blank_competitor_rows_do_not_become_observed():
    demand = _source(51, "market_demand", {"demand_observations": [
        {"metric": "monthly_search_volume", "unit": "searches/month", "period": "2026-10"},
    ]})
    competition = _source(52, "competition", {"competitors": [{}]})
    invalid_risk_timestamp = _source(53, "product_risk", {"risk_checks": [
        {"type": "trademark", "conclusion": "CLEAR", "source": "Registry",
         "searched_at": "recently", "query_terms": ["product term"]},
    ]})

    assessment = assess_profile(_profile(), [], [demand, competition, invalid_risk_timestamp])

    demand_result = assessment["dimensions"]["market_demand"]
    assert demand_result["status"] == "SOURCE_RECORDED_UNSTRUCTURED"
    assert demand_result["evidence"]["source_observations"][0]["value"] is None
    competition_result = assessment["dimensions"]["competition"]
    assert competition_result["status"] == "SOURCE_RECORDED_UNSTRUCTURED"
    assert competition_result["evidence"]["competitor_sample_count"] == 0
    risk_result = assessment["dimensions"]["product_risk"]
    assert risk_result["status"] == "INCOMPLETE_OR_UNKNOWN"
    assert risk_result["evidence"]["required_checks"]["trademark"]["checks"][0]["evidence_complete"] is False


def test_missing_selling_price_and_invalid_currency_suppress_cost_calculation():
    now = datetime.now(timezone.utc)
    missing_price = _source(61, "dynamic_cost", {
        "cost_as_of": now.isoformat(), "validity_days": 30,
        "fx_as_of": now.isoformat(), "fx_validity_days": 2,
        "cost_model": {"mode": "FBA", "price_currency": "USD", "cost_currency": "CNY",
                       "fx_rate": 7, "unit_cost": 10, "first_leg": 1,
                       "fulfillment_fee": 2, "storage_share": 0.1,
                       "platform_fee_rate": 0.15, "ad_plan": "NONE"},
    })
    no_price_cost = assess_profile(_profile(), [], [missing_price])["dimensions"]["dynamic_cost"]
    assert no_price_cost["status"] == "INCOMPLETE"
    assert no_price_cost["evidence"]["calculation"]["selling_price"] is None
    assert no_price_cost["evidence"]["calculation"]["margin"] is None

    invalid_currency = _source(62, "dynamic_cost", {
        "cost_model": {"mode": "FBA", "selling_price": 30, "price_currency": "US DOLLAR",
                       "cost_currency": "CNY", "fx_rate": 7, "unit_cost": 10},
    })
    invalid_cost = assess_profile(_profile(), [], [invalid_currency])["dimensions"]["dynamic_cost"]
    assert invalid_cost["status"] == "INCOMPLETE"
    assert invalid_cost["evidence"]["calculation"] is None
    assert any("price_currency" in field for field in invalid_cost["missing_fields"])


def test_weekly_fact_api_requires_explicit_quantity_revenue_and_currency():
    with pytest.raises(ValidationError):
        FactIn.model_validate({"week_start": "2026-11-16"})
    with pytest.raises(ValidationError):
        FactIn.model_validate({"week_start": "2026-11-16", "net_sales_qty": 0,
                              "net_revenue": 0, "currency": "US Dollar"})

    fact = FactIn.model_validate({"week_start": "2026-11-16", "net_sales_qty": 0,
                                  "net_revenue": 0, "currency": "usd"})
    assert fact.net_sales_qty == 0
    assert fact.net_revenue == 0
    assert fact.currency == "usd"

    for invalid_value in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValidationError):
            FactIn.model_validate({"week_start": "2026-11-16", "net_sales_qty": 1,
                                   "net_revenue": invalid_value, "currency": "USD"})
    with pytest.raises(ValidationError):
        FactIn.model_validate({"week_start": "2026-11-16", "net_sales_qty": 1,
                               "net_revenue": 10, "currency": "USD", "competition_index": 1.2})
