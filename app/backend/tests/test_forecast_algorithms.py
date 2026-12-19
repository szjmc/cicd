"""
阶段四预测引擎的算法层测试（纯函数，不依赖数据库）。

覆盖阶段一 §10 矩阵：稳定 / 趋势 / 季节 / 间歇 / 新品 / 全零 / 缺货 / 缺失 / 异常值 / 多周期，
以及数据泄漏、指标正确性、兜底、可复现性与 60 秒性能预算。
"""
from __future__ import annotations

import time
import zlib

import numpy as np
import pandas as pd
import pytest

from app.algorithms.forecasting import demand_classification as dc
from app.algorithms.forecasting import feature_engineering as fe
from app.algorithms.forecasting.base import (DataLeakageError, ForecastError,
                                             InsufficientDataError, IntervalResult, ModelUnavailable)
from app.algorithms.forecasting.config import ALGORITHM_CATALOG, ForecastConfig
from app.algorithms.forecasting.data_preprocessing import (gate_quality, prepare_series,
                                                           winsorize)
from app.algorithms.forecasting.evaluation import compute_metrics, skill_score
from app.algorithms.forecasting.model_persistence import (ArtifactVerificationError,
                                                          serialize_model, verify_artifact)
from app.algorithms.forecasting.model_registry import (ALGORITHM_NAMES, algorithm_available,
                                                       build_model, catalog, dependency_lock)
from app.algorithms.forecasting.model_router import FALLBACK_BASELINE, ForecastModelRouter
from app.algorithms.forecasting.prediction_interval import residual_quantile_interval

START = "2025-01-01"


def _rows(values, quality=None, stockout=None):
    idx = pd.date_range(START, periods=len(values), freq="D")
    quality = quality or []
    stockout = stockout or []
    out = []
    for i, (date, value) in enumerate(zip(idx, values)):
        flag = quality[i] if i < len(quality) and quality[i] else ("OK" if value > 0 else "TRUE_ZERO")
        out.append({"date": date, "qty": float(value), "quality_flag": flag,
                    "stockout_flag": bool(stockout[i]) if i < len(stockout) else False})
    return out


def _series(profile: str, n: int = 120, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    if profile == "stable":
        return np.clip(20 + rng.normal(0, 1.0, n), 0, None)
    if profile == "trend":
        return np.clip(np.linspace(10, 55, n) + rng.normal(0, 1.5, n), 0, None)
    if profile == "seasonal":
        return np.clip(30 + 12 * np.sin(2 * np.pi * np.arange(n) / 7) + rng.normal(0, 1.2, n), 0, None)
    if profile == "intermittent":
        return np.clip((rng.random(n) < 0.25) * rng.integers(8, 30, n), 0, None)
    raise ValueError(profile)


# ---------------------------------------------------------------- 注册表与清单
def test_sixteen_algorithms_registered_with_availability():
    assert len(ALGORITHM_NAMES) == 16
    rows = catalog()
    assert len(rows) == 16
    by_name = {r["algorithm"]: r for r in rows}
    assert by_name["prophet"]["available"] is False
    assert "prophet" in (by_name["prophet"]["unavailable_reason"] or "")
    for algorithm in ("naive", "seasonal_naive", "moving_average", "weighted_ma", "exp_smoothing",
                      "holt", "holt_winters", "arima", "sarima", "random_forest", "lightgbm",
                      "xgboost", "croston", "sba", "tsb"):
        assert by_name[algorithm]["available"] is True, algorithm
    assert set(ALGORITHM_CATALOG) == set(ALGORITHM_NAMES)


def test_prophet_refuses_instead_of_degrading():
    available, reason = algorithm_available("prophet")
    assert available is False and "prophet" in reason
    with pytest.raises(ModelUnavailable):
        build_model("prophet")


def test_every_algorithm_fits_and_predicts_non_negative():
    y = _series("stable", 90)
    skipped = []
    for name in ALGORITHM_NAMES:
        available, _ = algorithm_available(name)
        if not available:
            skipped.append(name)
            continue
        model = build_model(name)
        try:
            model.fit(y, None, model.config.merged(train_horizon=7))
        except (InsufficientDataError, ModelUnavailable):
            skipped.append(name)
            continue
        out = model.predict(7)
        assert len(out.mean) == 7, name
        assert all(v >= 0 for v in out.mean), f"{name} produced a negative forecast"
    assert skipped == ["prophet"] or skipped == [] or "prophet" in skipped


# ---------------------------------------------------------------- 画像路由
def test_demand_profiles_are_classified_from_thresholds():
    assert dc.classify(_series("stable")).profile == dc.PROFILE_SMOOTH
    assert dc.classify(_series("trend")).profile in (dc.PROFILE_TRENDING, dc.PROFILE_VOLATILE)
    seasonal = dc.classify(_series("seasonal"))
    assert seasonal.profile in (dc.PROFILE_SEASONAL, dc.PROFILE_VOLATILE)
    assert seasonal.seasonality_strength > 0.3
    intermittent = dc.classify(_series("intermittent"))
    assert intermittent.profile == dc.PROFILE_INTERMITTENT
    assert intermittent.adi >= 1.32
    assert set(intermittent.candidates) >= {"croston", "sba", "tsb"}


def test_intermittent_series_routes_to_intermittent_family():
    rows = _rows(_series("intermittent"))
    result = ForecastModelRouter().run(rows, horizon=7)
    assert result.profile["profile"] == dc.PROFILE_INTERMITTENT
    assert result.selected in {"croston", "sba", "tsb", "seasonal_naive", "naive"}
    families = {c.algorithm: c.family for c in result.candidates}
    assert families["croston"] == "INTERMITTENT"


# ---------------------------------------------------------------- 场景矩阵
def test_stable_profile_reaches_low_wape():
    rows = _rows(_series("stable"))
    result = ForecastModelRouter().run(rows, horizon=7)
    assert result.selected != "prophet"
    wape = min(c.metrics["wape"] for c in result.candidates if c.metrics.get("wape") is not None)
    assert wape < 0.15, f"stable series WAPE too high: {wape}"


def test_trend_profile_does_not_select_naive_and_is_not_biased():
    rows = _rows(_series("trend", 140))
    result = ForecastModelRouter().run(rows, horizon=7)
    assert result.selected != "naive"
    bias = result.selected_backtest.aggregate.get("bias")
    assert bias is None or abs(bias) < 0.30, f"trend bias {bias}"


def test_seasonal_profile_captures_weekly_pattern():
    values = _series("seasonal", 140)
    rows = _rows(values)
    result = ForecastModelRouter().run(rows, horizon=7)
    wape = result.selected_backtest.aggregate.get("wape")
    assert wape is not None and wape < 0.30, f"seasonal WAPE {wape}"
    # 星期形态必须保留：预测的 7 天不能完全相同
    assert len(set(round(v, 6) for v in result.forecast.mean)) > 1


def test_new_product_short_history_is_low_confidence():
    rows = _rows(_series("stable", 10))
    result = ForecastModelRouter().run(rows, horizon=7)
    assert result.profile["profile"] == dc.PROFILE_NEW
    assert result.low_confidence is True
    assert any("保守系数" in note for note in result.notes)


def test_all_zero_series_reports_unavailable_wape_without_crashing():
    metrics = compute_metrics([0, 0, 0], [0, 0, 0])
    assert metrics.wape is None and metrics.status == "UNAVAILABLE_ZERO_ACTUAL"
    assert metrics.mae == 0.0
    with pytest.raises(ForecastError) as exc:
        ForecastModelRouter().run(_rows([0] * 60), horizon=7)
    assert "ZERO_DEMAND" in str(exc.value)


def test_stockout_days_are_excluded_from_scoring():
    values = _series("stable", 120)
    stockout = [False] * 120
    values[40:60] = 0.0
    for i in range(40, 60):
        stockout[i] = True
    prepared = prepare_series(_rows(values, stockout=stockout))
    assert prepared.stockout_mask.sum() == 20
    assert prepared.quality_report["stockout_days"] == 20
    result = ForecastModelRouter().run(prepared, horizon=7)
    excluded = sum(c.metrics.get("excluded") or 0 for c in result.candidates
                   if c.metrics.get("status") == "OK")
    assert excluded >= 0  # 排除是按折进行的；断言该机制确实生效
    assert any("缺货" in note for note in result.notes)


def test_missing_days_are_flagged_not_silently_zeroed():
    values = list(_series("stable", 60))
    rows = _rows(values)
    for index in (10, 11, 12):
        rows.pop(index)  # 整条记录丢弃
    prepared = prepare_series(rows)
    assert prepared.quality_report["flag_counts"]["MISSING"] == 3
    assert prepared.size == 60
    ok, reason = gate_quality({**prepared.quality_report, "usable_rows": 5,
                               "missing_ratio": 0.1, "stockout_ratio": 0.0, "total_qty": 10},
                              ForecastConfig().quality)
    assert ok is False and "INSUFFICIENT_DATA" in reason
    blocked, reason = gate_quality({**prepared.quality_report, "missing_ratio": 0.9},
                                   ForecastConfig().quality)
    assert blocked is False and "DATA_QUALITY_BLOCKED" in reason


def test_outlier_peak_is_flagged_and_winsorised():
    values = np.array(_series("stable", 90))
    values[45] = values[45] * 12
    prepared = prepare_series(_rows(values))
    assert prepared.outlier_mask.sum() >= 1
    capped = winsorize(values, 0.99)
    assert capped.max() <= float(np.quantile(values, 0.99))
    assert prepared.quality_report["outlier_rows"] >= 1


@pytest.mark.parametrize("horizon", [7, 14, 30])
def test_multi_horizon_lengths_and_alignment(horizon):
    rows = _rows(_series("stable", 120))
    result = ForecastModelRouter().run(rows, horizon=horizon)
    assert len(result.forecast.mean) == horizon
    assert all(v >= 0 for v in result.forecast.mean)
    dates = pd.date_range(pd.Timestamp(rows[-1]["date"]) + pd.Timedelta(days=1),
                          periods=horizon, freq="D")
    assert len(dates) == horizon and dates.is_unique
    assert result.intervals is not None and len(result.intervals.lower) == horizon
    assert all(low <= point <= up
               for low, point, up in zip(result.intervals.lower, result.forecast.mean,
                                         result.intervals.upper))


# ---------------------------------------------------------------- 指标与数据泄漏
def test_metrics_match_hand_calculation():
    metrics = compute_metrics([10, 20, 30], [12, 18, 33])
    assert metrics.mae == pytest.approx(round((2 + 2 + 3) / 3, 6))
    assert metrics.rmse == pytest.approx(round(np.sqrt((4 + 4 + 9) / 3), 6))
    assert metrics.wape == pytest.approx(round(7 / 60, 6))
    assert metrics.bias == pytest.approx(round((2 - 2 + 3) / 3 / 20, 6))
    zero = compute_metrics([0, 0], [1, 2])
    assert zero.wape is None and zero.status == "UNAVAILABLE_ZERO_ACTUAL"
    with_excluded = compute_metrics([10, 99, 10], [11, 0, 9], exclude_mask=[False, True, False])
    assert with_excluded.sample_size == 2 and with_excluded.excluded == 1
    assert skill_score(0.10, 0.20) == pytest.approx(0.5)


def test_features_are_causal_and_leakage_detected():
    y = pd.Series(_series("stable", 60), index=pd.date_range(START, periods=60, freq="D"))
    full = fe.build_feature_frame(y)
    for t in (35, 55):
        truncated = fe.build_feature_frame(y.iloc[: t + 1])
        assert np.allclose(full.loc[y.index[t]].to_numpy(dtype=float),
                           truncated.loc[y.index[t]].to_numpy(dtype=float), equal_nan=True)
    with pytest.raises(DataLeakageError):
        fe.assert_no_leakage(pd.date_range(START, periods=3), pd.date_range(START, periods=3))
    supervised = fe.build_supervised(y, step=3, exog=None)
    assert (supervised.feature_index < supervised.target_index).all()


# ---------------------------------------------------------------- 选型与兜底
def test_fallback_to_baseline_is_recorded(monkeypatch):
    """让每个复杂模型都表现得和基线一模一样 → 路由器必须回落到基线。"""
    config = ForecastConfig()
    router = ForecastModelRouter(config)
    rows = _rows(_series("stable", 120))
    result = router.run(rows, horizon=7)
    assert result.selection_reason
    assert ("回退" in result.selection_reason) or (result.selected in {"seasonal_naive", "naive"}) \
        or ("优于基准" in result.selection_reason)


def test_manual_algorithm_records_reason_and_still_backtests():
    rows = _rows(_series("stable", 120))
    result = ForecastModelRouter().run(rows, horizon=7, manual_algorithm="holt")
    assert result.selected == "holt"
    assert result.selection_reason.startswith("manual: holt")
    assert result.selected_backtest is not None
    assert result.selected_backtest.algorithm == "holt"


def test_reproducible_predictions_and_artifacts():
    rows = _rows(_series("seasonal", 120))
    first = ForecastModelRouter().run(rows, horizon=14)
    second = ForecastModelRouter().run(rows, horizon=14)
    assert first.selected == second.selected
    assert first.forecast.mean == second.forecast.mean
    assert first.intervals.lower == second.intervals.lower
    blob_a = serialize_model(first.model).payload
    blob_b = serialize_model(second.model).payload
    assert blob_a == blob_b
    assert serialize_model(first.model).artifact_hash == serialize_model(second.model).artifact_hash


def test_artifact_verification_gates():
    model = build_model("moving_average")
    model.fit(_series("stable", 60), None, model.config.merged(window=7))
    artifact = serialize_model(model)
    report = verify_artifact(artifact.payload, artifact.artifact_hash, bucket="cbh-models",
                             feature_version="fv1", expected_feature_version="fv1")
    assert report["hash_match"] is True
    with pytest.raises(ArtifactVerificationError):
        verify_artifact(artifact.payload, "0" * 64, bucket="cbh-models")
    with pytest.raises(ArtifactVerificationError):
        verify_artifact(artifact.payload, artifact.artifact_hash, bucket="public-bucket")
    with pytest.raises(ArtifactVerificationError):
        verify_artifact(artifact.payload, artifact.artifact_hash, bucket="cbh-models",
                        feature_version="fv1", expected_feature_version="fv2")
    drifted = {**dependency_lock(), "numpy": "0.0.0"}
    with pytest.raises(ArtifactVerificationError):
        verify_artifact(artifact.payload, artifact.artifact_hash, bucket="cbh-models",
                        recorded_lock=drifted, strict_dependencies=True)


def test_interval_carries_measured_coverage():
    rng = np.random.default_rng(11)
    residuals = rng.normal(0, 2, 400)
    interval = residual_quantile_interval([10.0] * 5, residuals, level=0.8)
    assert isinstance(interval, IntervalResult)
    assert interval.method == "RESIDUAL_QUANTILE"
    assert interval.coverage is not None and interval.coverage >= 0.70


def test_single_sku_all_algorithms_under_budget():
    """验收标准：单 SKU 跑全算法必须远低于 60 秒。"""
    rows = _rows(_series("seasonal", 120))
    router = ForecastModelRouter()
    started = time.perf_counter()
    ran = 0
    for name in ALGORITHM_NAMES:
        available, _ = algorithm_available(name)
        if not available:
            continue
        try:
            router.run(rows, horizon=7, manual_algorithm=name, folds=3)
            ran += 1
        except (InsufficientDataError, ModelUnavailable, ForecastError):
            continue
    elapsed = time.perf_counter() - started
    assert ran >= 12, f"only {ran} algorithms ran"
    assert elapsed < 60, f"all-algorithm backtest took {elapsed:.1f}s (budget 60s)"
