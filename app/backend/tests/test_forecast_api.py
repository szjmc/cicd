"""
阶段四预测引擎的 API 与持久化测试。

覆盖：异步任务立即返回、任务执行与落库、选型理由、回测行、
特征快照、模型版本生命周期（训练 → 发布 → 带哈希校验的预测 → 下线 → 回滚）、
产物被篡改时拒绝加载、prophet 不可用、跨组织隔离。
"""
from __future__ import annotations

import time

import pytest

from app.infrastructure.database.session import SessionLocal
from app.models.forecast import (ForecastBacktestRun, ForecastEvaluation, ForecastFeature,
                                 ForecastModelVersion, ForecastResult, ForecastTask)
from app.models.storage import StorageObject


def _wait_task(client, headers, forecast_task_id: int, timeout: float = 180.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        detail = client.get(f"/api/v1/forecasts/tasks/{forecast_task_id}", headers=headers).json()["data"]
        if detail["task"]["status"] in ("SUCCESS", "FAILED"):
            return detail
        time.sleep(1.0)
    raise AssertionError(f"forecast task {forecast_task_id} did not finish in {timeout}s")


def _create(client, headers, **payload) -> dict:
    resp = client.post("/api/v1/forecasts/tasks", headers=headers, json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def test_algorithms_endpoint_lists_sixteen(client, admin_headers):
    data = client.get("/api/v1/forecasts/algorithms", headers=admin_headers).json()["data"]
    assert data["total"] == 16
    assert data["available"] == 15
    prophet = next(a for a in data["algorithms"] if a["algorithm"] == "prophet")
    assert prophet["available"] is False and prophet["unavailable_reason"]


def test_sku_catalogue_and_profile_preview(client, admin_headers):
    skus = client.get("/api/v1/forecasts/skus", headers=admin_headers).json()["data"]
    assert skus["skus"], "no SKU with daily sales"
    assert skus["coverage"]["available"] is True
    sku_id = skus["skus"][0]["sku_id"]
    profile = client.get(f"/api/v1/forecasts/profile/{sku_id}", headers=admin_headers).json()["data"]
    assert profile["profile"]["profile"] in {"SMOOTH", "INTERMITTENT", "SEASONAL", "TRENDING",
                                             "VOLATILE", "NEW_PRODUCT"}
    assert profile["quality"]["rows"] > 0
    assert profile["data_version"]


def test_task_create_is_async_and_persists_everything(client, admin_headers):
    skus = client.get("/api/v1/forecasts/skus", headers=admin_headers).json()["data"]["skus"]
    sku_id = skus[0]["sku_id"]
    created = _create(client, admin_headers, sku_id=sku_id, horizon_days=7)
    assert created["async"] is True and created["task_id"] and created["async_task_id"]
    started = time.time()
    detail = _wait_task(client, admin_headers, created["task_id"])
    assert time.time() - started < 180
    assert detail["task"]["status"] == "SUCCESS", detail["task"]["error_message"]
    assert detail["task"]["selected_algorithm"]
    assert detail["selection_reason"]
    assert len(detail["results"]) == 7
    for row in detail["results"]:
        assert row["qty"] >= 0
        assert row["interval_method"] in {"RESIDUAL_QUANTILE", "RESIDUAL_SIGMA", "BACKTEST_ERROR",
                                          "NONE"}
        assert row["status"] == "FORECAST"
    assert len(detail["backtests"]) >= 3
    assert all(b["windows"] >= 1 for b in detail["backtests"])
    assert detail["quality_report"]["rows"] > 0
    assert detail["profile"]["profile"]

    db = SessionLocal()
    try:
        assert db.query(ForecastResult).filter(
            ForecastResult.task_id == created["task_id"]).count() == 7
        assert db.query(ForecastBacktestRun).filter(
            ForecastBacktestRun.task_id == created["task_id"]).count() >= 3
        assert db.query(ForecastFeature).filter(
            ForecastFeature.task_id == created["task_id"]).count() == 1
        evaluations = db.query(ForecastEvaluation).filter(
            ForecastEvaluation.task_id == created["task_id"]).all()
        assert evaluations and all(e.status for e in evaluations)
        feature = db.query(ForecastFeature).filter(
            ForecastFeature.task_id == created["task_id"]).first()
        assert feature.schema_def["n_features"] >= 10
        assert feature.data_version == detail["task"]["input_data_version"]
    finally:
        db.close()


def test_sync_task_and_reproducible_rerun(client, admin_headers):
    skus = client.get("/api/v1/forecasts/skus", headers=admin_headers).json()["data"]["skus"]
    sku_id = skus[0]["sku_id"]
    first = _create(client, admin_headers, sku_id=sku_id, horizon_days=7, sync=True)
    assert first["outcome"]["status"] == "SUCCESS"
    rerun = client.post(f"/api/v1/forecasts/tasks/{first['task_id']}/rerun",
                        headers=admin_headers)
    assert rerun.status_code == 200, rerun.text
    body = rerun.json()["data"]
    assert body["identical"] is True, body
    assert body["data_version_before"] == body["data_version_after"]


def test_results_backtests_evaluations_endpoints(client, admin_headers):
    skus = client.get("/api/v1/forecasts/skus", headers=admin_headers).json()["data"]["skus"]
    created = _create(client, admin_headers, sku_id=skus[0]["sku_id"], horizon_days=14, sync=True)
    task_id = created["task_id"]
    results = client.get(f"/api/v1/forecasts/results?task_id={task_id}", headers=admin_headers).json()["data"]
    assert len(results) == 14 and results[0]["date"] < results[-1]["date"]
    backtests = client.get(f"/api/v1/forecasts/backtests?task_id={task_id}", headers=admin_headers).json()["data"]
    assert backtests and all("aggregate" in b for b in backtests)
    evaluations = client.get(f"/api/v1/forecasts/evaluations?task_id={task_id}", headers=admin_headers).json()["data"]
    assert evaluations and evaluations[0]["status"] in {"OK", "UNAVAILABLE_ZERO_ACTUAL"}


def test_model_version_lifecycle(client, admin_headers):
    skus = client.get("/api/v1/forecasts/skus", headers=admin_headers).json()["data"]["skus"]
    sku_id = skus[0]["sku_id"]
    trained = client.post("/api/v1/forecasts/models/train", headers=admin_headers,
                          json={"algorithm": "exp_smoothing", "sku_id": sku_id,
                                "horizon_days": 7}).json()["data"]
    assert trained["status"] == "DRAFT"
    artifact = trained["artifact"]
    assert artifact["bucket"] == "cbh-models" and artifact["hash"] and artifact["storage_object_id"]
    assert trained["dependency_lock"]["numpy"]

    db = SessionLocal()
    try:
        obj = db.get(StorageObject, artifact["storage_object_id"])
        assert obj is not None and obj.bucket_name == "cbh-models"
        assert obj.file_hash == artifact["hash"]
        # 数据库只存元数据 —— 绝不存二进制载荷
        assert obj.file_size == artifact["size"]
    finally:
        db.close()

    published = client.post(f"/api/v1/forecasts/models/{trained['id']}/publish",
                            headers=admin_headers).json()["data"]
    assert published["status"] == "PUBLISHED" and published["published_at"]

    predicted = client.post(f"/api/v1/forecasts/models/{trained['id']}/predict",
                            headers=admin_headers,
                            json={"horizon_days": 7}).json()["data"]
    assert predicted["verification"]["hash_match"] is True
    assert predicted["verification"]["feature_version_ok"] is True
    assert len(predicted["forecast"]["mean"]) == 7

    offlined = client.post(f"/api/v1/forecasts/models/{trained['id']}/offline",
                           headers=admin_headers).json()["data"]
    assert offlined["status"] == "OFFLINE"

    again = client.post(f"/api/v1/forecasts/models/{trained['id']}/publish",
                        headers=admin_headers).json()["data"]
    assert again["status"] == "PUBLISHED"
    rolled = client.post("/api/v1/forecasts/models/rollback", headers=admin_headers,
                         json={"algorithm": "exp_smoothing", "version_id": trained["id"]}
                         ).json()["data"]
    assert rolled["status"] == "PUBLISHED"

    listed = client.get("/api/v1/forecasts/models?algorithm=exp_smoothing",
                        headers=admin_headers).json()["data"]
    assert any(row["id"] == trained["id"] for row in listed)


def test_tampered_artifact_is_rejected(client, admin_headers):
    skus = client.get("/api/v1/forecasts/skus", headers=admin_headers).json()["data"]["skus"]
    trained = client.post("/api/v1/forecasts/models/train", headers=admin_headers,
                          json={"algorithm": "moving_average", "sku_id": skus[0]["sku_id"],
                                "horizon_days": 7}).json()["data"]
    db = SessionLocal()
    try:
        version = db.get(ForecastModelVersion, trained["id"])
        version.artifact_hash = "0" * 64  # 模拟哈希漂移 / 被篡改的对象
        db.commit()
    finally:
        db.close()
    resp = client.post(f"/api/v1/forecasts/models/{trained['id']}/predict",
                       headers=admin_headers, json={"horizon_days": 7})
    assert resp.status_code == 400
    assert "HASH_MISMATCH" in resp.text or "ARTIFACT_REJECTED" in resp.text


def test_prophet_and_bad_horizon_rejected(client, admin_headers):
    skus = client.get("/api/v1/forecasts/skus", headers=admin_headers).json()["data"]["skus"]
    bad_algo = client.post("/api/v1/forecasts/tasks", headers=admin_headers,
                           json={"sku_id": skus[0]["sku_id"], "algorithm": "prophet"})
    assert bad_algo.status_code == 400 and "MODEL_UNAVAILABLE" in bad_algo.text
    bad_horizon = client.post("/api/v1/forecasts/tasks", headers=admin_headers,
                              json={"sku_id": skus[0]["sku_id"], "horizon_days": 45})
    assert bad_horizon.status_code == 400 and "HORIZON_NOT_SUPPORTED" in bad_horizon.text


def test_missing_daily_sales_rejected(client, admin_headers):
    resp = client.post("/api/v1/forecasts/tasks", headers=admin_headers,
                       json={"sku_id": 999999, "horizon_days": 7})
    assert resp.status_code == 400
    assert "NO_DAILY_SALES" in resp.text


def test_cross_org_isolation(client, admin_headers, second_org_headers):
    skus = client.get("/api/v1/forecasts/skus", headers=admin_headers).json()["data"]["skus"]
    created = _create(client, admin_headers, sku_id=skus[0]["sku_id"], horizon_days=7, sync=True)
    # 其它组织无法读取该任务、其结果或模型版本
    assert client.get(f"/api/v1/forecasts/tasks/{created['task_id']}",
                      headers=second_org_headers).status_code == 404
    other_results = client.get(f"/api/v1/forecasts/results?task_id={created['task_id']}",
                               headers=second_org_headers).json()["data"]
    assert other_results == []
    other_versions = client.get("/api/v1/forecasts/models", headers=second_org_headers).json()["data"]
    assert other_versions == []
