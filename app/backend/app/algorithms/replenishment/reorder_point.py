"""
再订货点辅助函数（薄封装，使文档中提到的模块真实存在）。

公式本身在 :mod:`safety_stock` 里，因为 SS 与 ROP 共享同一组输入；
本模块只是按设计文档与 service 层使用的名字把它们暴露出来。
"""
from app.algorithms.replenishment.safety_stock import (reorder_point,  # noqa: F401 —— 导入但未使用（此处为注册副作用）
                                                       target_stock)

__all__ = ["reorder_point", "target_stock"]
