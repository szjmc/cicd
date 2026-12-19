"""
Prophet（可选依赖，阶段一 §3 可选算法）。

本项目**故意**不安装 Prophet（锁定依赖里没有 PyTorch / 重型 CMDStan）。
保留该类是为了让路由器能列出它、报告不可用、并拒绝假装可用 ——
已注册但不可用的模型必须抛错，绝不悄悄退化成另一个算法。
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from app.algorithms.forecasting.base import (ForecastModel, ForecastOutput, ModelConfig,
                                             ModelUnavailable)


class ProphetModel(ForecastModel):
    name = "prophet"
    family = "OPTIONAL"
    requires = ("prophet",)
    cost_weight = 1.20

    @staticmethod
    def dependency_available() -> bool:
        try:
            import prophet  # noqa: F401 —— 导入但未使用（此处为注册副作用）
            return True
        except Exception:
            return False

    def fit(self, y: Sequence[float] | np.ndarray, X=None, config: ModelConfig | None = None):
        if not self.dependency_available():
            raise ModelUnavailable(
                "prophet: 依赖未安装（可选算法）。已注册不等于可执行，请安装 prophet 后再启用。")
        raise ModelUnavailable("prophet: 适配器在依赖可用时仍需显式启用，当前构建不提供训练路径。")

    def predict(self, horizon: int) -> ForecastOutput:  # pragma: no cover —— 覆盖率不统计
        raise ModelUnavailable("prophet: 不可用")
