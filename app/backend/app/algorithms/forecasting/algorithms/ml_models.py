"""
机器学习家族：RandomForest（多输出）/ LightGBM / XGBoost（直接多步）。

策略（阶段一 §3 多步表）：
* ``random_forest`` → **多输出**：一个估计器一次给出全部 ``horizon`` 步。
* ``lightgbm`` / ``xgboost`` → **直接多步**：每一步 ``s`` 一个 booster，用 ``t`` 时刻特征
  训练目标 ``y[t+s]``；因此绝不使用递归反馈。

确定性是硬要求（同输入 ⇒ 字节完全一致的输出），所以线程数固定为 1、随机种子固定。
"""
from __future__ import annotations

from typing import Sequence

import numpy as np
import pandas as pd

from app.algorithms.forecasting import feature_engineering as fe
from app.algorithms.forecasting.base import (ForecastModel, ForecastOutput, InsufficientDataError,
                                             ModelConfig, ModelUnavailable)

MIN_TRAIN_ROWS = 21


class _MLBase(ForecastModel):
    family = "ML"
    uses_exog = True
    serialization_format = "PICKLE"  # 已拟合的估计器
    min_rows = MIN_TRAIN_ROWS

    def _prepare(self, y, config: ModelConfig | None, exog: pd.DataFrame | None):
        self._y = self._as_array(y)
        self.config = config or ModelConfig()
        horizon = int(self.config.params.get("train_horizon", self.config.horizon or 7))
        self.train_horizon = max(1, min(horizon, 30))
        self.exog = exog
        return self._y

    # 子类各自构建一个估计器
    def _estimator(self, seed: int):
        raise NotImplementedError


class RandomForestModel(_MLBase):
    """在因果特征矩阵上训练的多输出 RandomForest。"""

    name = "random_forest"
    family = "ML"
    requires = ("sklearn",)
    cost_weight = 0.90

    def _estimator(self, seed: int):
        from sklearn.ensemble import RandomForestRegressor
        return RandomForestRegressor(
            n_estimators=int(self.config.params.get("n_estimators", 120)),
            max_depth=self.config.params.get("max_depth", 6),
            min_samples_leaf=int(self.config.params.get("min_samples_leaf", 2)),
            random_state=seed, n_jobs=1, bootstrap=True,
        )

    def fit(self, y: Sequence[float] | np.ndarray, X: pd.DataFrame | None = None,
            config: ModelConfig | None = None):
        self._prepare(y, config, X)
        try:
            X_train, Y = fe.build_multioutput(
                pd.Series(self._y, index=pd.date_range("2000-01-01", periods=self._y.size, freq="D")),
                self.train_horizon, self.exog)
        except InsufficientDataError:
            raise InsufficientDataError(
                f"random_forest: 历史 {self._y.size} 天不足以构造多输出样本（需 ≥ {self.min_rows + self.train_horizon}）")
        if X_train.shape[0] < self.min_rows:
            raise InsufficientDataError(f"random_forest: 样本 {X_train.shape[0]} < {self.min_rows}")
        self.model = self._estimator(self.config.random_seed)
        self.model.fit(X_train.to_numpy(dtype=float), Y)
        self.columns = list(X_train.columns)
        self._X_train = X_train
        self.fitted = True
        return self

    def predict(self, horizon: int) -> ForecastOutput:
        if not self.fitted:
            raise RuntimeError("random_forest: predict() before fit()")
        rows = fe.future_features(
            pd.Series(self._y, index=pd.date_range("2000-01-01", periods=self._y.size, freq="D")),
            horizon, self.exog)
        frame = rows.reindex(columns=self.columns).ffill().fillna(0.0).astype(float)
        raw = np.asarray(self.model.predict(frame.to_numpy(dtype=float)), dtype=float).ravel()
        values = list(raw[:horizon])
        if len(values) < horizon:  # pragma: no cover —— 防御性分支
            values += [values[-1] if values else 0.0] * (horizon - len(values))
        return self._output(values, extras={
            "method": "multi_output_direct", "n_estimators": self.model.n_estimators,
            "n_samples": int(self._X_train.shape[0]),
            "top_importance": fe.feature_importance(self.model, self.columns)})


class _BoostedDirectModel(_MLBase):
    """直接多步：每个预测步一个估计器，用平移后的目标训练。"""

    def _fit_one(self, X: pd.DataFrame, target: np.ndarray, step: int):
        estimator = self._estimator(self.config.random_seed + step)
        self._train(estimator, X, target, step)
        return estimator

    def _train(self, estimator, X: pd.DataFrame, target: np.ndarray, step: int) -> None:
        estimator.fit(X.to_numpy(dtype=float), target)

    def fit(self, y: Sequence[float] | np.ndarray, X: pd.DataFrame | None = None,
            config: ModelConfig | None = None):
        self._prepare(y, config, X)
        series = pd.Series(self._y, index=pd.date_range("2000-01-01", periods=self._y.size, freq="D"))
        self.models: dict[int, object] = {}
        self.columns: list[str] = []
        skipped: list[int] = []
        for step in range(1, self.train_horizon + 1):
            try:
                data = fe.build_supervised(series, step=step, exog=self.exog)
            except InsufficientDataError:
                skipped.append(step)
                continue
            if data.X.shape[0] < self.min_rows:
                skipped.append(step)
                continue
            self.models[step] = self._fit_one(data.X, data.y, step)
            self.columns = data.columns
        if not self.models:
            raise InsufficientDataError(
                f"{self.name}: 历史 {self._y.size} 天不足以训练任何直接多步模型")
        self.skipped_steps = skipped
        self.fitted = True
        return self

    def predict(self, horizon: int) -> ForecastOutput:
        if not self.fitted:
            raise RuntimeError(f"{self.name}: predict() before fit()")
        series = pd.Series(self._y, index=pd.date_range("2000-01-01", periods=self._y.size, freq="D"))
        rows = fe.future_features(series, horizon, self.exog)
        frame = rows.reindex(columns=self.columns).ffill().fillna(0.0).astype(float)
        matrix = frame.to_numpy(dtype=float)
        last_available = max(self.models)
        values = []
        for step in range(1, horizon + 1):
            model = self.models.get(step) or self.models[min(last_available, max(self.models))]
            values.append(float(np.asarray(model.predict(matrix[step - 1:step]), dtype=float)[0]))
        return self._output(values, extras={
            "method": "direct_multi_step", "steps_fitted": sorted(self.models),
            "steps_skipped": list(getattr(self, "skipped_steps", [])),
            "top_importance": fe.feature_importance(self.models.get(1), self.columns)})


class LightGBMModel(_BoostedDirectModel):
    name = "lightgbm"
    family = "ML"
    requires = ("lightgbm",)
    cost_weight = 1.00

    def _estimator(self, seed: int):
        try:
            import lightgbm as lgb
        except Exception as exc:  # pragma: no cover —— 依赖守卫
            raise ModelUnavailable(f"lightgbm 依赖不可用: {exc}")
        params = self.config.params
        return lgb.LGBMRegressor(
            n_estimators=int(params.get("n_estimators", 120)),
            learning_rate=float(params.get("learning_rate", 0.08)),
            num_leaves=int(params.get("num_leaves", 15)),
            min_child_samples=int(params.get("min_child_samples", 5)),
            subsample=float(params.get("subsample", 0.9)),
            subsample_freq=1,
            colsample_bytree=float(params.get("colsample_bytree", 0.9)),
            random_state=seed,
            deterministic=True,
            force_row_wise=True,
            n_jobs=1,
            verbose=-1,
        )


class XGBoostModel(_BoostedDirectModel):
    name = "xgboost"
    family = "ML"
    requires = ("xgboost",)
    cost_weight = 1.05

    def _estimator(self, seed: int):
        try:
            import xgboost as xgb
        except Exception as exc:  # pragma: no cover —— 依赖守卫
            raise ModelUnavailable(f"xgboost 依赖不可用: {exc}")
        params = self.config.params
        return xgb.XGBRegressor(
            n_estimators=int(params.get("n_estimators", 120)),
            learning_rate=float(params.get("learning_rate", 0.08)),
            max_depth=int(params.get("max_depth", 3)),
            min_child_weight=float(params.get("min_child_weight", 1.0)),
            subsample=float(params.get("subsample", 0.9)),
            colsample_bytree=float(params.get("colsample_bytree", 0.9)),
            reg_lambda=float(params.get("reg_lambda", 1.0)),
            random_state=seed,
            n_jobs=1,
            tree_method="hist",
        )
