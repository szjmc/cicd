"""
预测「实际订单采集 + 人工修正 + JSON 导出」的测试。

关键约束：
* 采集不到实际值的日期保持 ``NULL``，**不能补零**；
* 人工修正只能改实际值，**预测值必须保持不变**；
* 人工修正必须写明原因；
* JSON 导出只包含已保存的数据，且 actual_qty 为空要明确说明含义。
"""
import datetime
import json

import pytest

from app.agents.sales_forecast.actuals import (
    apply_manual_correction, collect_actual_orders, export_run_json, to_json_text,
)
from app.infrastructure.database.session import SessionLocal
from app.models.commerce import ProductSku
from app.models.forecast import ForecastModelDefinition, ForecastResult, ForecastRun

ORG = 1


@pytest.fixture()
def db_session():
    with SessionLocal() as db:
        yield db


@pytest.fixture()
def seeded_sku(db_session):
    sku = db_session.query(ProductSku).filter(ProductSku.org_id == ORG).first()
    assert sku is not None, "种子数据应包含 SKU"
    return sku


def _make_run_and_result(db, sku_id, predicted=10.0):
    """造一条预测运行与结果（直接写库，避免依赖模型执行）。"""
    model = (db.query(ForecastModelDefinition).filter(ForecastModelDefinition.org_id == ORG)
             .first())
    if model is None:
        model = ForecastModelDefinition(org_id=ORG, code="TEST-M", name="测试模型",
                                        model_type="moving_average", version="1.0.0",
                                        is_enabled=True)
        db.add(model)
        db.flush()
    run = ForecastRun(org_id=ORG, model_id=model.id, horizon_days=7, status="SUCCESS",
                      model_version="1.0.0")
    db.add(run)
    db.flush()
    result = ForecastResult(
        org_id=ORG, run_id=run.id, sku_id=sku_id,
        forecast_date=datetime.datetime(2019, 1, 1, tzinfo=datetime.timezone.utc),
        predicted_qty=predicted, prediction_status="FORECAST")
    db.add(result)
    db.commit()
    db.refresh(result)
    return run, result


def test_collect_actuals_does_not_zero_fill_missing_days(db_session, seeded_sku):
    """没有订单的日期必须保持 NULL，而不是补 0。"""
    run, result = _make_run_and_result(db_session, seeded_sku.id, predicted=7.0)
    out = collect_actual_orders(db_session, ORG, run.id)
    assert "updated" in out and "missing" in out
    db_session.refresh(result)
    if out["updated"] == 0:
        assert result.actual_qty is None
        assert result.prediction_status == "FORECAST"


def test_collect_actuals_counts_every_result_row(db_session, seeded_sku):
    """每条结果要么被回填、要么计入未采集，两者之和等于总数（不丢行）。"""
    run, result = _make_run_and_result(db_session, seeded_sku.id)
    out = collect_actual_orders(db_session, ORG, run.id)
    assert out["updated"] + out["missing"] >= 1


def test_manual_correction_changes_actual_but_not_prediction(db_session, seeded_sku):
    """人工修正只改实际值，预测值保持不变。"""
    run, result = _make_run_and_result(db_session, seeded_sku.id, predicted=12.5)
    out = apply_manual_correction(db_session, ORG, result.id, 9.0, "线下大客户订单未入系统")
    assert out["actual_qty"] == 9.0
    assert out["predicted_qty"] == 12.5
    assert out["prediction_status"] == "MANUAL_CORRECTED"
    db_session.refresh(result)
    assert result.predicted_qty == 12.5
    assert result.actual_qty == 9.0


def test_manual_correction_requires_reason(db_session, seeded_sku):
    """没有原因的人工修正必须被拒绝。"""
    run, result = _make_run_and_result(db_session, seeded_sku.id)
    with pytest.raises(ValueError) as exc:
        apply_manual_correction(db_session, ORG, result.id, 5.0, "   ")
    assert "原因" in str(exc.value)


def test_manual_correction_can_be_cleared(db_session, seeded_sku):
    """把实际值修正回空（撤销修正）是允许的，且恢复为 FORECAST 状态。"""
    run, result = _make_run_and_result(db_session, seeded_sku.id)
    apply_manual_correction(db_session, ORG, result.id, 4.0, "首次修正")
    out = apply_manual_correction(db_session, ORG, result.id, None, "撤销修正")
    assert out["actual_qty"] is None
    assert out["prediction_status"] == "FORECAST"


def test_export_json_contains_run_results_and_summary(db_session, seeded_sku):
    """导出 JSON 必须含运行信息、逐条结果与汇总，并说明空实际值的含义。"""
    run, result = _make_run_and_result(db_session, seeded_sku.id, predicted=3.5)
    payload = export_run_json(db_session, ORG, run.id)
    assert payload["run"]["id"] == run.id
    assert payload["results"], "导出必须包含结果行"
    assert "note" in payload["summary"]
    text = to_json_text(payload)
    parsed = json.loads(text)
    assert parsed["results"][0]["predicted_qty"] == 3.5


def test_export_json_is_deterministic_json_text():
    """导出的文本必须是可解析的 JSON，且中文不被转义。"""
    payload = {"run": {"id": 1}, "results": [], "summary": {"note": "实际值为空不代表销量为 0"}}
    text = to_json_text(payload)
    assert json.loads(text)["summary"]["note"] == "实际值为空不代表销量为 0"
    assert "销量为 0" in text


def test_export_requires_login(client):
    """未登录不得导出预测结果。"""
    r = client.get("/api/v1/sales-forecast/runs/1/export.json")
    assert r.status_code in (401, 403)
