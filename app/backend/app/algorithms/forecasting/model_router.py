"""
ForecastModelRouter：数据体检 → 画像 → 候选 → 滚动回测 → 排序 → 选型
→ 预测 →（由调用方落库）。

路由器刻意保持纯函数：不碰数据库，也不上传产物。
``selection_reason`` 永远有值，人工干预与兜底也不例外，
因为"为什么用这个模型"必须可审计（阶段一 §6）。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from app.algorithms.forecasting import demand_classification as dc
from app.algorithms.forecasting import prediction_interval as pi
from app.algorithms.forecasting.backtesting import BacktestResult, backtest_model
from app.algorithms.forecasting.base import (ForecastError, ForecastModel, ForecastOutput,
                                             InsufficientDataError, IntervalResult, ModelConfig,
                                             ModelUnavailable)
from app.algorithms.forecasting.config import ALGORITHM_CATALOG, FAMILY_COST, ForecastConfig
from app.algorithms.forecasting.data_preprocessing import (PreparedSeries, gate_quality,
                                                           prepare_series)
from app.algorithms.forecasting.model_registry import algorithm_available, build_model

BASELINE_NAMES = ("seasonal_naive", "naive")
FALLBACK_BASELINE = "seasonal_naive"


@dataclass
class CandidateResult:
    algorithm: str
    family: str
    backtest: BacktestResult | None
    metrics: dict
    cost_penalty: float
    stability_penalty: float
    business_fit_penalty: float
    score: float | None = None
    rank: int | None = None
    status: str = "OK"  # OK | SKIPPED（成功 | 跳过）
    skip_reason: str | None = None

    def as_dict(self) -> dict:
        return {
            "algorithm": self.algorithm, "family": self.family, "status": self.status,
            "skip_reason": self.skip_reason, "metrics": self.metrics,
            "cost_penalty": round(self.cost_penalty, 4),
            "stability_penalty": round(self.stability_penalty, 4),
            "business_fit_penalty": round(self.business_fit_penalty, 4),
            "score": None if self.score is None else round(self.score, 6),
            "rank": self.rank,
            "backtest": self.backtest.as_dict() if self.backtest else None,
        }


@dataclass
class RouterResult:
    selected: str
    selection_reason: str
    fallback_used: bool
    manual: bool
    profile: dict
    quality: dict
    candidates: list[CandidateResult]
    forecast: ForecastOutput
    intervals: IntervalResult | None
    data_version: str
    feature_version: str
    horizon: int
    duration_ms: int
    model: ForecastModel | None = None
    notes: list[str] = field(default_factory=list)
    low_confidence: bool = False
    selected_backtest: BacktestResult | None = None

    def as_dict(self) -> dict:
        return {
            "selected_algorithm": self.selected, "selection_reason": self.selection_reason,
            "fallback_used": self.fallback_used, "manual": self.manual,
            "low_confidence": self.low_confidence,
            "profile": self.profile, "quality": self.quality, "horizon": self.horizon,
            "data_version": self.data_version, "feature_version": self.feature_version,
            "duration_ms": self.duration_ms, "notes": self.notes,
            "forecast": {**self.forecast.as_dict(),
                         "intervals": self.intervals.as_dict() if self.intervals else None},
            "candidates": [c.as_dict() for c in self.candidates],
        }


def _rank(values: list[float | None]) -> list[float]:
    """从 0 开始归一化的排名（0 = 最好）。``None`` 排到最差位置。"""
    known = [(i, v) for i, v in enumerate(values) if v is not None]
    ranks = [1.0] * len(values)
    if not known:
        return ranks
    ordered = sorted(known, key=lambda kv: kv[1])
    denominator = max(len(known) - 1, 1)
    for position, (index, _) in enumerate(ordered):
        ranks[index] = position / denominator
    return ranks


class ForecastModelRouter:
    """自动算法选型，并强制保留基线兜底。"""

    def __init__(self, config: ForecastConfig | None = None) -> None:
        self.config = config or ForecastConfig()

    # ------------------------------------------------------------------ 数据体检
    def prepare(self, rows: list[dict]) -> PreparedSeries:
        return prepare_series(rows, self.config)

    def check_quality(self, prepared: PreparedSeries,
                      profile: str | None = None) -> tuple[bool, str | None]:
        return gate_quality(prepared.quality_report, self.config.quality, profile)

    # ------------------------------------------------------------------ 候选算法
    def candidate_names(self, profile: str, manual: str | None = None) -> tuple[str, ...]:
        if manual:
            return (manual,)
        names = list(self.config.candidates_for(profile))
        for baseline in (FALLBACK_BASELINE, "naive"):
            if baseline not in names:
                names.append(baseline)
        return tuple(dict.fromkeys(names))

    # ------------------------------------------------------------------ 主入口
    def run(self, rows: list[dict] | PreparedSeries, horizon: int = 7,
            manual_algorithm: str | None = None, folds: int | None = None,
            min_train: int | None = None) -> RouterResult:
        started = time.perf_counter()
        if horizon not in self.config.allowed_horizons and horizon > 30:
            raise ForecastError(f"HORIZON_NOT_SUPPORTED: {horizon}（允许 7/14/30，>30 禁止递归外推）")
        if horizon <= 0:
            raise ForecastError("HORIZON_INVALID: horizon 必须为正整数")
        prepared = rows if isinstance(rows, PreparedSeries) else self.prepare(rows)
        values = prepared.values
        profile = dc.classify(values, self.config.thresholds, self.config,
                              usable_mask=prepared.usable_mask())
        ok, reason = self.check_quality(prepared, profile.profile)
        if not ok:
            raise ForecastError(reason or "DATA_QUALITY_BLOCKED")

        names = self.candidate_names(profile.profile, manual_algorithm)
        fold_count = folds or self.config.backtest_folds
        min_train_days = min_train or self.config.min_train_observations
        # 序列过短：收缩训练窗口（因而收缩折数），而不是
        # 假装存在 28 天的一折。折数的缩减会记录在结果备注里。
        short_history = values.size < min_train_days + horizon
        if short_history:
            min_train_days = max(3, values.size - horizon)
        notes_prefix: list[str] = []
        if short_history:
            notes_prefix.append(
                f"历史仅 {values.size} 天，训练窗口压缩到 {min_train_days} 天（回测折叠数相应减少）")

        # 缺货日 / 上线前日不参与打分
        exclude = prepared.stockout_mask | ~prepared.usable_mask()

        results: list[CandidateResult] = []
        for name in names:
            meta = ALGORITHM_CATALOG.get(name, {})
            family = meta.get("family", "BASE")
            available, unavailable_reason = algorithm_available(name)
            if not available:
                results.append(CandidateResult(
                    algorithm=name, family=family, backtest=None,
                    metrics={"status": "UNAVAILABLE", "wape": None, "mae": None,
                             "rmse": None, "bias": None, "mape": None},
                    cost_penalty=FAMILY_COST.get(family, 1.0), stability_penalty=0.0,
                    business_fit_penalty=0.0, status="SKIPPED",
                    skip_reason=unavailable_reason))
                continue
            model_config = ModelConfig(horizon=horizon, random_seed=self.config.random_seed,
                                       params={"train_horizon": horizon})
            try:
                model = build_model(name, model_config)
                backtest = backtest_model(model, values, horizon, model_config,
                                          folds=fold_count, min_train=min_train_days,
                                          exclude_mask=exclude, dates=prepared.dates)
            except (InsufficientDataError, ModelUnavailable, ForecastError) as exc:
                results.append(CandidateResult(
                    algorithm=name, family=family, backtest=None,
                    metrics={"status": "SKIPPED", "wape": None, "mae": None, "rmse": None,
                             "bias": None, "mape": None},
                    cost_penalty=FAMILY_COST.get(family, 1.0), stability_penalty=0.0,
                    business_fit_penalty=0.0, status="SKIPPED", skip_reason=str(exc)))
                continue
            except Exception as exc:  # noqa: BLE001 —— 单个算法出错不应终止整次运行
                results.append(CandidateResult(
                    algorithm=name, family=family, backtest=None,
                    metrics={"status": "ERROR", "wape": None, "mae": None, "rmse": None,
                             "bias": None, "mape": None, "error": str(exc)[:200]},
                    cost_penalty=FAMILY_COST.get(family, 1.0), stability_penalty=0.0,
                    business_fit_penalty=0.0, status="SKIPPED",
                    skip_reason=f"FIT_ERROR: {str(exc)[:160]}"))
                continue
            stability = float(backtest.aggregate.get("stability") or 0.0)
            business_penalty = 0.0
            if profile.profile == dc.PROFILE_INTERMITTENT and family == "BASELINE":
                business_penalty = 0.5  # 扁平均值会误表达稀疏需求
            if profile.profile != dc.PROFILE_INTERMITTENT and family == "INTERMITTENT":
                business_penalty = 0.7  # Croston 家族用在稠密需求上会系统性低估
            results.append(CandidateResult(
                algorithm=name, family=family, backtest=backtest, metrics=backtest.aggregate,
                cost_penalty=FAMILY_COST.get(family, 1.0), stability_penalty=stability,
                business_fit_penalty=business_penalty))

        scored = [c for c in results if c.status == "OK"]
        if not scored:
            raise ForecastError(
                "NO_ALGORITHM_AVAILABLE: 所有候选算法均不可用 — "
                + "; ".join(f"{c.algorithm}: {c.skip_reason}" for c in results)[:400])

        self._score(scored)
        selected, selection_reason, fallback_used = self._select(scored, manual_algorithm)

        # 在全量历史上重新拟合胜出模型并预测
        chosen = next(c for c in scored if c.algorithm == selected)
        model = build_model(selected, ModelConfig(horizon=horizon,
                                                  random_seed=self.config.random_seed,
                                                  params={"train_horizon": horizon}))
        model.fit(values, prepared.exog if model.uses_exog else None,
                  ModelConfig(horizon=horizon, random_seed=self.config.random_seed,
                              params={"train_horizon": horizon}))
        forecast = model.predict(horizon)

        residuals = chosen.backtest.residuals if chosen.backtest is not None else np.empty(0)
        fold_wapes = ([f.metrics.get("wape") for f in chosen.backtest.folds] if chosen.backtest else None)
        intervals = pi.attach_interval(forecast, residuals, level=self.config.interval_level,
                                       fold_wapes=fold_wapes)

        notes: list[str] = list(notes_prefix)
        low_confidence = profile.profile == dc.PROFILE_NEW
        if low_confidence:
            factor = self.config.new_product_conservative_factor
            forecast.mean = [round(v * factor, 6) for v in forecast.mean]
            intervals.lower = [round(v * factor, 6) for v in intervals.lower]
            intervals.upper = [round(v * factor, 6) for v in intervals.upper]
            notes.append(f"新品尝鲜期：可比转移需求 × {factor} 保守系数，置信度低")
        if prepared.quality_report["stockout_days"]:
            notes.append(f"窗口内 {prepared.quality_report['stockout_days']} 天缺货，"
                         f"已按 {self.config.stockout_mode} 处理并排除评分")
        if prepared.outlier_mask.any():
            notes.append(f"识别到 {int(prepared.outlier_mask.sum())} 个异常峰值（已打标，未静默删除）")
        if forecast.clipped_negative:
            notes.append(f"{forecast.clipped_negative} 个预测值为负，已截断为 0 并记录")

        return RouterResult(
            selected=selected, selection_reason=selection_reason, fallback_used=fallback_used,
            manual=bool(manual_algorithm), profile=profile.as_dict(),
            quality=prepared.quality_report, candidates=results, forecast=forecast,
            intervals=intervals, data_version=prepared.data_version,
            feature_version="fv1", horizon=horizon,
            duration_ms=int((time.perf_counter() - started) * 1000), model=model,
            notes=notes, low_confidence=low_confidence, selected_backtest=chosen.backtest,
        )

    # ------------------------------------------------------------------ 打分
    def _score(self, scored: list[CandidateResult]) -> None:
        weights = self.config.weights
        wape_ranks = _rank([c.metrics.get("wape") for c in scored])
        mae_ranks = _rank([c.metrics.get("mae") for c in scored])
        rmse_ranks = _rank([c.metrics.get("rmse") for c in scored])
        bias_ranks = _rank([abs(c.metrics["bias"]) if c.metrics.get("bias") is not None else None
                            for c in scored])
        for index, candidate in enumerate(scored):
            candidate.score = (
                weights.wape * wape_ranks[index]
                + weights.mae * mae_ranks[index]
                + weights.rmse * rmse_ranks[index]
                + weights.bias * bias_ranks[index]
                - weights.stability * min(candidate.stability_penalty, 1.0)
                - weights.cost * min(candidate.cost_penalty, 1.5)
                + weights.business_fit * candidate.business_fit_penalty
            )
        ordered = sorted(scored, key=lambda c: (c.score if c.score is not None else 9e9))
        for position, candidate in enumerate(ordered, start=1):
            candidate.rank = position

    def _select(self, scored: list[CandidateResult], manual: str | None) -> tuple[str, str, bool]:
        if manual:
            if not any(c.algorithm == manual for c in scored):
                # 人工指定了不存在的算法：以前是 StopIteration（500），现在明确报参数错误
                raise ValueError(f"人工指定的算法 {manual} 不在本次候选集内")
            return manual, f"manual: {manual}（人工指定算法，跳过路由但仍记录回测）", False

        def wape_of(name: str) -> float | None:
            for candidate in scored:
                if candidate.algorithm == name:
                    return candidate.metrics.get("wape")
            return None

        baseline_name = next((n for n in BASELINE_NAMES if wape_of(n) is not None), None)
        baseline_wape = wape_of(baseline_name) if baseline_name else None
        best = min((c for c in scored if c.rank == 1), key=lambda c: c.score or 0)
        improvement = None
        if baseline_wape and best.metrics.get("wape") is not None and best.algorithm != baseline_name:
            improvement = (baseline_wape - best.metrics["wape"]) / baseline_wape

        if best.algorithm in BASELINE_NAMES:
            return (best.algorithm,
                    f"{best.algorithm} 在综合评分中排名第一"
                    f"（WAPE={best.metrics.get('wape')}，基准本身最优）", False)
        if improvement is None:
            return (baseline_name or best.algorithm,
                    f"{best.algorithm} 缺少可比 WAPE，回退 {baseline_name} 以保证可解释性", True)
        if improvement < self.config.weights.min_improvement:
            return (baseline_name,
                    f"复杂模型未显著优于基准（ΔWAPE={improvement:.2%} < "
                    f"{self.config.weights.min_improvement:.0%}），回退 {baseline_name}", True)
        return (best.algorithm,
                f"{best.algorithm} 优于基准 {baseline_name} {improvement:.2%}"
                f"（WAPE={best.metrics.get('wape')} vs {baseline_wape}），综合评分第一", False)


def run_router(rows: list[dict], horizon: int = 7, manual_algorithm: str | None = None,
               config: ForecastConfig | None = None) -> RouterResult:
    return ForecastModelRouter(config).run(rows, horizon=horizon,
                                           manual_algorithm=manual_algorithm)
