"""
M6 智能补货算法层（纯函数，无框架依赖）。

模块划分与 `docs/阶段一/05-补货方案设计.md` 一一对应：
``demand_calculator`` / ``safety_stock`` / ``reorder_point``（并入 safety_stock）/
``constraints`` / ``optimizer`` / ``risk``。
"""
from app.algorithms.replenishment import (config, constraints, demand_calculator, optimizer,
                                          risk, safety_stock)

__all__ = ["config", "constraints", "demand_calculator", "optimizer", "risk", "safety_stock"]
