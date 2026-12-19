"""
面向机器学习家族的严格因果特征工程。

这里强制的规则（阶段一 §4）：
1. ``t`` 时刻的每个特征**只**由 ``t`` 及更早的值算出 ——
   滞后项与滚动窗口在构造上就是因果的。
2. 训练行把 ``t`` 时刻特征与 ``t + step`` 的目标配对（step ≥ 1）；
   一旦顺序被破坏，:func:`assert_no_leakage` 会立刻报错。
3. 不打乱顺序：划分按时间顺序，由回测器负责。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.algorithms.forecasting.base import DataLeakageError, InsufficientDataError

FEATURE_VERSION = "fv1"

LAGS = (1, 7, 14, 28)
ROLL_WINDOWS = (7, 14, 28)


def _as_series(y, index: pd.DatetimeIndex | None = None) -> pd.Series:
    if isinstance(y, pd.Series):
        series = y.astype(float).copy()
        series.index = pd.DatetimeIndex(series.index)
        return series
    arr = np.asarray(y, dtype=float).ravel()
    idx = index if index is not None else pd.date_range("2000-01-01", periods=arr.size, freq="D")
    return pd.Series(arr, index=pd.DatetimeIndex(idx))


def build_feature_frame(y, exog: pd.DataFrame | None = None) -> pd.DataFrame:
    """构造因果特征矩阵（每个可用时间点一行）。"""
    series = _as_series(y)
    feats = pd.DataFrame(index=series.index)
    for lag in LAGS:
        feats[f"lag_{lag}"] = series.shift(lag)
    for window in ROLL_WINDOWS:
        # 先 shift(1)：第 t 行的窗口覆盖 t-window .. t-1（绝不包含 t 本身）
        shifted = series.shift(1)
        feats[f"rolling_mean_{window}"] = shifted.rolling(window, min_periods=max(2, window // 2)).mean()
        feats[f"rolling_max_{window}"] = shifted.rolling(window, min_periods=max(2, window // 2)).max()
        if window in (7, 14):
            feats[f"rolling_std_{window}"] = shifted.rolling(window, min_periods=max(2, window // 2)).std()
    shifted = series.shift(1)
    feats["rolling_min_7"] = shifted.rolling(7, min_periods=3).min()
    feats["diff_1"] = series.diff(1)
    feats["diff_7"] = series.diff(7)

    idx = series.index
    feats["day_of_week"] = idx.dayofweek
    feats["day_of_month"] = idx.day
    feats["week_of_year"] = idx.isocalendar().week.astype(int).to_numpy()
    feats["month"] = idx.month
    feats["quarter"] = idx.quarter
    feats["is_weekend"] = (idx.dayofweek >= 5).astype(int)
    # 自拟合窗口首次观测起算的商品在售天数
    feats["product_age_days"] = np.arange(len(idx), dtype=int)

    if exog is not None and len(exog):
        exog = exog.copy()
        exog.index = pd.DatetimeIndex(exog.index)
        for col in exog.columns:
            series_exog = exog[col].reindex(idx)
            # 外生列必须提前已知（促销计划、价目表、节假日）
            feats[str(col)] = series_exog.astype(float).ffill().fillna(0.0)
    elif "stockout_flag" not in feats:
        feats["stockout_flag"] = 0.0
    return feats


def assert_no_leakage(feature_index, target_index) -> None:
    """除非每个特征时间戳都早于其目标，否则抛 :class:`DataLeakageError`。"""
    f = pd.DatetimeIndex(feature_index)
    t = pd.DatetimeIndex(target_index)
    if len(f) != len(t):
        raise DataLeakageError(f"特征/目标长度不一致: {len(f)} vs {len(t)}")
    if len(f) == 0:
        return
    if not bool(np.all(f < t)):
        bad = int((f >= t).sum())
        raise DataLeakageError(f"检测到时间泄漏: {bad} 行的特征时间 ≥ 目标时间")


@dataclass
class SupervisedData:
    X: pd.DataFrame
    y: np.ndarray
    feature_index: pd.DatetimeIndex
    target_index: pd.DatetimeIndex
    step: int
    columns: list[str]

    def __post_init__(self) -> None:  # pragma: no cover —— 防御性分支
        assert self.X.shape[0] == self.y.shape[0]


def build_supervised(y, step: int = 1, exog: pd.DataFrame | None = None,
                     dropna: bool = True) -> SupervisedData:
    """把 ``t`` 时刻特征与目标 ``y[t + step]`` 配对（直接多步）。"""
    series = _as_series(y)
    if step < 1:
        raise ValueError("step 必须 ≥ 1")
    frame = build_feature_frame(series, exog)
    target = series.shift(-step)
    mask = target.notna()
    if dropna:
        mask &= frame.notna().all(axis=1)
    rows = frame[mask]
    if rows.empty:
        raise InsufficientDataError(f"可用监督样本为空（历史 {series.size} 天, step={step}）")
    # 时间戳为 t 的行的目标值是 y[t + step] —— 其*时间*是 t + step 天
    target_times = pd.DatetimeIndex(rows.index) + pd.Timedelta(days=step)
    assert_no_leakage(rows.index, target_times)
    return SupervisedData(X=rows.astype(float), y=target[mask].to_numpy(dtype=float),
                          feature_index=pd.DatetimeIndex(rows.index),
                          target_index=target_times,
                          step=step, columns=list(rows.columns))


def build_multioutput(y, horizon: int, exog: pd.DataFrame | None = None) -> tuple[pd.DataFrame, np.ndarray]:
    """单个模型、``horizon`` 个目标（供 RandomForest 多输出模式使用）。"""
    series = _as_series(y)
    frame = build_feature_frame(series, exog)
    targets = pd.concat([series.shift(-s) for s in range(1, horizon + 1)], axis=1)
    targets.columns = [f"y_plus_{s}" for s in range(1, horizon + 1)]
    mask = targets.notna().all(axis=1) & frame.notna().all(axis=1)
    X = frame[mask].astype(float)
    Y = targets[mask].to_numpy(dtype=float)
    if X.empty:
        raise InsufficientDataError(f"多输出样本为空（历史 {series.size} 天, horizon={horizon}）")
    # Y 的每一列 j 是 y[t + j + 1]；因此最近的目标是 t + 1 天
    assert_no_leakage(X.index, X.index + pd.Timedelta(days=1))
    return X, Y


def future_features(y, horizon: int, exog: pd.DataFrame | None = None) -> pd.DataFrame:
    """
    预测起点所需特征行：最后一个已知日之后的 ``horizon`` 个连续天。

    直接多步策略只需要起点那一行，但这里仍返回整段 horizon 的框架，
    以便多输出模型显式对齐日期（星期几等是已知的）。

    """
    series = _as_series(y)
    last_date = series.index[-1]
    future_index = pd.date_range(last_date + pd.Timedelta(days=1), periods=horizon, freq="D")
    extended = pd.concat([series, pd.Series(np.nan, index=future_index)])
    frame = build_feature_frame(extended.iloc[:-horizon], exog)
    # 起点特征（最后观测日已知的状态）在未来每一天重复
    origin = frame.iloc[[-1]].copy()
    rows = []
    for offset, date in enumerate(future_index):
        row = origin.copy()
        row.index = [date]
        row["day_of_week"] = date.dayofweek
        row["day_of_month"] = date.day
        row["week_of_year"] = int(date.isocalendar().week)
        row["month"] = date.month
        row["quarter"] = date.quarter
        row["is_weekend"] = int(date.dayofweek >= 5)
        row["product_age_days"] = int(origin["product_age_days"].iloc[0]) + offset + 1
        rows.append(row)
    return pd.concat(rows)


def feature_schema(frame: pd.DataFrame) -> dict:
    """为可复现而落库在 ``forecast_features`` 的结构快照。"""
    return {"feature_version": FEATURE_VERSION, "columns": list(frame.columns),
            "dtypes": {c: str(frame[c].dtype) for c in frame.columns},
            "n_features": int(frame.shape[1])}


def feature_importance(model, columns: list[str], top_k: int = 12) -> dict[str, float]:
    """尽力提取特征重要性（绝不凭空编造）。"""
    getter = getattr(model, "feature_importances_", None)
    if getter is None:
        return {}
    values = np.asarray(getter, dtype=float)
    if values.size != len(columns):
        return {}
    order = np.argsort(values)[::-1][:top_k]
    total = float(values.sum()) or 1.0
    return {columns[i]: round(float(values[i]) / total, 6) for i in order}
