"""
序列准备：日历补齐、质量标记、缺货截断、异常值处理。

本模块是缺失日变成数字的**唯一**地方。它绝不凭空造需求：
缺失日保留其 ``quality_flag``，缺货处理显式且可逆（``CENSORED_UPPER_BOUND`` 对 ``DROP``）。
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from app.algorithms.forecasting.base import InsufficientDataError
from app.algorithms.forecasting.config import DataQualityThresholds, ForecastConfig

QUALITY_FLAGS = ("OK", "TRUE_ZERO", "PRE_LAUNCH", "STOCKOUT", "COLLECT_FAIL", "MISSING")
UNUSABLE_FLAGS = ("PRE_LAUNCH", "MISSING", "COLLECT_FAIL")


@dataclass
class PreparedSeries:
    """补全日历后无空洞的日序列，含下游需要的全部列。"""

    dates: pd.DatetimeIndex
    values: np.ndarray                   # 观测到的（可能已被截断的）数量
    quality_flags: list[str]
    stockout_mask: np.ndarray            # 需求被缺货截断的位置为 True
    outlier_mask: np.ndarray             # 稳健 z 分数标记（绝不悄悄丢弃）
    data_version: str                    # 精确输入的哈希 → 可复现性
    exog: pd.DataFrame = field(default_factory=pd.DataFrame)
    quality_report: dict = field(default_factory=dict)

    @property
    def size(self) -> int:
        return int(self.values.size)

    def series(self) -> pd.Series:
        return pd.Series(self.values, index=self.dates, name="qty")

    def usable_mask(self) -> np.ndarray:
        """可以参与打分 / 作为目标值的行（排除上线前、缺失与采集失败）。"""
        return np.array([q not in UNUSABLE_FLAGS for q in self.quality_flags], dtype=bool)


def _robust_outliers(values: np.ndarray, mad_z: float) -> np.ndarray:
    """基于 MAD 的稳健 z 分数；返回布尔掩码（只标记，不删除）。"""
    if values.size < 8:
        return np.zeros(values.size, dtype=bool)
    median = float(np.median(values))
    mad = float(np.median(np.abs(values - median)))
    if mad <= 0:
        return np.zeros(values.size, dtype=bool)
    z = 0.6745 * (values - median) / mad
    return np.abs(z) > mad_z


def winsorize(values: np.ndarray, quantile: float = 0.99) -> np.ndarray:
    """把极端峰值压到指定分位数（由模型/路由配置显式开启）。"""
    if values.size == 0:
        return values
    cap = float(np.quantile(values, quantile))
    return np.minimum(values, cap)


def fingerprint(dates: pd.DatetimeIndex, values: np.ndarray, flags: list[str],
                stockout: np.ndarray) -> str:
    payload = "|".join(f"{d.date()}:{v:.4f}:{f}:{int(s)}"
                       for d, v, f, s in zip(dates, values, flags, stockout))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def prepare_series(rows: list[dict], config: ForecastConfig | None = None,
                   start: str | None = None, end: str | None = None,
                   exog_cols: tuple[str, ...] = ("promotion_flag", "price", "stockout_flag")) -> PreparedSeries:
    """
    把原始日行归一化成稠密、带标记、可复现的序列。

    ``rows`` 来自 ``sku_daily_sales``（或等价数据源），至少含
    ``date``、``qty``/``net_qty``，可选 ``quality_flag`` / ``stockout_flag``。

    """
    cfg = config or ForecastConfig()
    if not rows:
        raise InsufficientDataError("NO_DATA: 该 SKU 在所选窗口内没有日销量记录")

    frame = pd.DataFrame(rows)
    date_col = "date" if "date" in frame.columns else "sales_date"
    frame[date_col] = pd.to_datetime(frame[date_col])
    qty_col = "net_qty" if "net_qty" in frame.columns else "qty"
    frame = frame.sort_values(date_col).drop_duplicates(subset=[date_col], keep="last")
    frame = frame.set_index(date_col)

    full_index = pd.date_range(frame.index.min(), frame.index.max(), freq="D")
    frame = frame.reindex(full_index)

    values = frame[qty_col].astype(float).to_numpy()
    values = np.nan_to_num(values, nan=0.0)
    flags: list[str] = []
    stockout = np.zeros(full_index.size, dtype=bool)
    for position, (_, row) in enumerate(frame.iterrows()):
        raw_flag = row.get("quality_flag")
        present = not pd.isna(row.get(qty_col))
        if isinstance(raw_flag, str) and raw_flag in QUALITY_FLAGS:
            flag = raw_flag
        elif not present:
            flag = "MISSING"
        else:
            flag = "OK" if values[position] > 0 else "TRUE_ZERO"
        flags.append(flag)
        so = row.get("stockout_flag")
        stockout[position] = bool(so) if not pd.isna(so) else flag == "STOCKOUT"

    exog = pd.DataFrame(index=full_index)
    for col in exog_cols:
        if col in frame.columns:
            exog[col] = frame[col].astype(float).fillna(0.0).to_numpy()
        else:
            exog[col] = 0.0

    outliers = _robust_outliers(values, cfg.quality.outlier_mad_z)

    # 缺货处理：按需求上界截断，而不是相信被截断的 0
    modelled = values.copy()
    if cfg.stockout_mode == "CENSORED_UPPER_BOUND" and stockout.any():
        usable_non_stockout = values[~stockout & np.array([f == "OK" for f in flags])]
        if usable_non_stockout.size:
            upper = float(np.quantile(usable_non_stockout[-14:] if usable_non_stockout.size >= 14
                                      else usable_non_stockout, 0.75))
            modelled[stockout] = np.maximum(modelled[stockout], upper)
    elif cfg.stockout_mode == "DROP" and stockout.any():
        modelled[stockout] = np.nan

    report = quality_report(flags, stockout, outliers, values, cfg.quality)
    return PreparedSeries(
        dates=pd.DatetimeIndex(full_index), values=modelled, quality_flags=flags,
        stockout_mask=stockout, outlier_mask=outliers,
        data_version=fingerprint(pd.DatetimeIndex(full_index), modelled, flags, stockout),
        exog=exog, quality_report=report,
    )


def quality_report(flags: list[str], stockout: np.ndarray, outliers: np.ndarray,
                   raw_values: np.ndarray, thresholds: DataQualityThresholds) -> dict:
    n = len(flags)
    counts = {flag: flags.count(flag) for flag in QUALITY_FLAGS}
    usable = sum(1 for flag in flags if flag not in UNUSABLE_FLAGS)
    missing_ratio = round((counts["MISSING"] + counts["COLLECT_FAIL"]) / n, 4) if n else 1.0
    stockout_ratio = round(float(stockout.sum()) / n, 4) if n else 0.0
    return {
        "rows": n,
        "flag_counts": counts,
        "usable_rows": usable,
        "usable_ratio": round(usable / n, 4) if n else 0.0,
        "missing_ratio": missing_ratio,
        "stockout_ratio": stockout_ratio,
        "stockout_days": int(stockout.sum()),
        "outlier_rows": int(outliers.sum()),
        "total_qty": round(float(np.nansum(raw_values)), 3),
        "nonzero_days": int((np.nan_to_num(raw_values) > 0).sum()),
        "thresholds": thresholds.as_dict(),
    }


def gate_quality(report: dict, thresholds: DataQualityThresholds,
                 profile: str | None = None) -> tuple[bool, str | None]:
    """
    数据不可用就拒绝建模（宁可直接拒绝，也不产出噪声）。

    ``NEW_PRODUCT`` 走借用需求路径，只需一周观测；其它画像必须满足
    ``min_effective_observations``。

    """
    required = (thresholds.new_product_min_observations
                if profile == "NEW_PRODUCT" else thresholds.min_effective_observations)
    if report["usable_rows"] < required:
        return False, (f"INSUFFICIENT_DATA: 有效观测 {report['usable_rows']} < {required}")
    if report["missing_ratio"] > thresholds.max_missing_ratio:
        return False, (f"DATA_QUALITY_BLOCKED: 缺失率 {report['missing_ratio']:.0%} > "
                       f"{thresholds.max_missing_ratio:.0%}")
    if report["stockout_ratio"] > thresholds.max_stockout_ratio:
        return False, (f"DATA_QUALITY_BLOCKED: 缺货占比 {report['stockout_ratio']:.0%} > "
                       f"{thresholds.max_stockout_ratio:.0%}，需求被严重截断")
    if report["total_qty"] <= 0:
        return False, "ZERO_DEMAND: 窗口内总销量为 0，不拟合时序模型（预测恒为 0）"
    return True, None
