"""
按文档既定顺序收敛约束（阶段一 §2）。

1. MOQ            4. 预算（任务级，按风险优先级截断）
2. 整箱             5. 仓库容量
3. 供应商产能上限    6. 保质期      7. 多仓调拨建议

每个约束都是纯函数，返回 ``(数量, 警告, 详情)``，因此可以单独测试，
也能把"做了哪些调整"如实呈现给审批人。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.algorithms.replenishment.config import (SUGGESTION_NONE, SUGGESTION_PURCHASE,
                                                SUGGESTION_TRANSFER, WARN_BUDGET_LIMITED,
                                                WARN_CAPACITY_LIMITED, WARN_CASE_PACK,
                                                WARN_MOQ_APPLIED, WARN_SHELF_LIFE_RISK,
                                                WARN_STORAGE_LIMITED, WARN_TRANSFER_SUGGESTED)


@dataclass
class ConstraintOutcome:
    quantity: int
    warnings: list[str] = field(default_factory=list)
    adjustments: list[dict] = field(default_factory=list)
    suggestion_type: str = SUGGESTION_PURCHASE
    blocked: bool = False

    def add(self, name: str, before: int, after: int, note: str, warning: str | None = None):
        if before != after:
            self.adjustments.append({"constraint": name, "before": before, "after": after,
                                     "note": note})
            if warning and warning not in self.warnings:
                self.warnings.append(warning)


def apply_moq(qty: int, moq: int) -> tuple[int, dict | None]:
    """``Q < MOQ → Q = MOQ``（绝不悄悄低于供应商起订量出货）。"""
    if qty <= 0 or moq <= 1:
        return qty, None
    if qty < moq:
        return int(moq), {"constraint": "MOQ", "before": qty, "after": int(moq),
                          "note": f"低于 MOQ({moq})，按 MOQ 起订"}
    return qty, None


def apply_case_pack(qty: int, case_pack: int) -> tuple[int, dict | None]:
    """``Q = ceil(Q / case_pack) × case_pack``。"""
    if qty <= 0 or case_pack <= 1:
        return qty, None
    rounded = int(math.ceil(qty / case_pack) * case_pack)
    if rounded != qty:
        return rounded, {"constraint": "CASE_PACK", "before": qty, "after": rounded,
                         "note": f"向上取整到整箱 {case_pack}"}
    return qty, None


def apply_supplier_capacity(qty: int, monthly_capacity: int | None,
                            already_ordered: int = 0) -> tuple[int, dict | None]:
    """按该周期剩余的供应商产能封顶。"""
    if qty <= 0 or monthly_capacity is None:
        return qty, None
    remaining = max(0, int(monthly_capacity) - int(already_ordered))
    if qty > remaining:
        return remaining, {"constraint": "SUPPLIER_CAPACITY", "before": qty, "after": remaining,
                           "note": f"供应商剩余产能 {remaining}（月产能 {monthly_capacity} − 已下单 {already_ordered}）"}
    return qty, None


def apply_warehouse_capacity(qty: int, position: float,
                             capacity_units: int | None) -> tuple[int, dict | None]:
    """``IP + Q ≤ 容量`` → 收缩 Q，且不低于零。"""
    if qty <= 0 or capacity_units is None:
        return qty, None
    headroom = int(max(0, int(capacity_units) - int(max(0.0, position))))
    if qty > headroom:
        return headroom, {"constraint": "WAREHOUSE_CAPACITY", "before": qty, "after": headroom,
                          "note": f"仓位余量 {headroom}（容量 {capacity_units} − 库存位置 {position:.0f}）"}
    return qty, None


def apply_shelf_life(qty: int, mean_daily: float, shelf_life_days: int | None,
                     safety_factor: float = 0.85) -> tuple[int, dict | None]:
    """按保质期前真实可售量封顶。"""
    if qty <= 0 or not shelf_life_days or mean_daily <= 0:
        return qty, None
    sellable = int(math.floor(mean_daily * shelf_life_days * safety_factor))
    if qty > sellable:
        return max(0, sellable), {"constraint": "SHELF_LIFE", "before": qty,
                                  "after": max(0, sellable),
                                  "note": (f"保质期 {shelf_life_days} 天 × 日均 {mean_daily:.2f} × "
                                           f"{safety_factor:.0%} 最多可售 {max(0, sellable)}")}
    return qty, None


def transfer_suggestion(qty: int, other_warehouse_stock: int, unit_cost: float,
                        logistics_cost: float, transfer_cost_ratio: float = 0.6
                        ) -> dict | None:
    """当其它仓库调拨比采购更便宜时，给出调拨建议。"""
    if qty <= 0 or other_warehouse_stock <= 0:
        return None
    transferable = min(qty, int(other_warehouse_stock))
    purchase_cost = transferable * (unit_cost + logistics_cost)
    transfer_cost = transferable * logistics_cost * 0.5  # 内部调拨，无采购成本
    if transfer_cost >= purchase_cost * transfer_cost_ratio:
        return None
    return {"suggestion_type": SUGGESTION_TRANSFER, "transferable_qty": transferable,
            "transfer_cost": round(transfer_cost, 2),
            "purchase_cost_equivalent": round(purchase_cost, 2),
            "note": f"同组织他仓可调拨 {transferable} 件，成本约为采购的 "
                    f"{transfer_cost / max(purchase_cost, 1e-9):.0%}"}


def converge(quantity: int, *, moq: int = 1, case_pack: int = 1,
             supplier_capacity: int | None = None, already_ordered: int = 0,
             position: float = 0.0, warehouse_capacity: int | None = None,
             mean_daily: float = 0.0, shelf_life_days: int | None = None,
             shelf_life_safety_factor: float = 0.85,
             other_warehouse_stock: int = 0, unit_cost: float = 0.0,
             logistics_cost: float = 0.0, transfer_cost_ratio: float = 0.6) -> ConstraintOutcome:
    """应用第 1–3 号与第 5–7 号约束（预算在优化器里跨条目处理）。"""
    outcome = ConstraintOutcome(quantity=int(quantity))
    if quantity <= 0:
        outcome.suggestion_type = SUGGESTION_NONE
        return outcome

    qty, change = apply_moq(outcome.quantity, moq)
    outcome.quantity = qty
    if change:
        outcome.add(change["constraint"], change["before"], change["after"], change["note"],
                    WARN_MOQ_APPLIED)

    qty, change = apply_case_pack(outcome.quantity, case_pack)
    outcome.quantity = qty
    if change:
        outcome.add(change["constraint"], change["before"], change["after"], change["note"],
                    WARN_CASE_PACK)

    qty, change = apply_supplier_capacity(outcome.quantity, supplier_capacity, already_ordered)
    outcome.quantity = qty
    if change:
        outcome.add(change["constraint"], change["before"], change["after"], change["note"],
                    WARN_CAPACITY_LIMITED)

    qty, change = apply_warehouse_capacity(outcome.quantity, position, warehouse_capacity)
    outcome.quantity = qty
    if change:
        outcome.add(change["constraint"], change["before"], change["after"], change["note"],
                    WARN_STORAGE_LIMITED)

    qty, change = apply_shelf_life(outcome.quantity, mean_daily, shelf_life_days,
                                   shelf_life_safety_factor)
    outcome.quantity = qty
    if change:
        outcome.add(change["constraint"], change["before"], change["after"], change["note"],
                    WARN_SHELF_LIFE_RISK)

    transfer = transfer_suggestion(outcome.quantity, other_warehouse_stock, unit_cost,
                                   logistics_cost, transfer_cost_ratio)
    if transfer:
        if outcome.quantity > 0:
            # 调拨比采购便宜 → 建议改为调拨（数量仍保留，由审批人决定执行方式）
            outcome.suggestion_type = SUGGESTION_TRANSFER
        outcome.warnings.append(WARN_TRANSFER_SUGGESTED)
        outcome.adjustments.append({"constraint": "TRANSFER", "before": outcome.quantity,
                                    "after": outcome.quantity,
                                    "note": transfer["note"],
                                    "transfer": transfer})
    if outcome.quantity <= 0:
        outcome.suggestion_type = SUGGESTION_NONE
        outcome.blocked = True
    return outcome


@dataclass
class BudgetOutcome:
    applied: bool
    budget_limit: float | None
    committed: float
    truncated: list[dict]
    warnings: list[str]
    over_budget: bool

    def as_dict(self) -> dict:
        return {"budget_applied": self.applied, "budget_limit": self.budget_limit,
                "budget_committed": round(self.committed, 2),
                "truncated_items": self.truncated, "warnings": self.warnings,
                "over_budget": self.over_budget}


def apply_budget(items: list[dict], budget_limit: float | None, allow_override: bool = False,
                 override_ratio: float = 0.0) -> BudgetOutcome:
    """
    按风险优先级截断，使风险最低的条目在预算削减时优先保留。

    ``items`` 必须已带 ``suggested_qty`` / ``unit_cost_total`` / ``risk_level``；
    列表就地修改（数量/金额），并返回逐条处理报告。

    """
    if budget_limit is None or budget_limit <= 0:
        return BudgetOutcome(False, budget_limit, 0.0, [], [], False)
    ceiling = float(budget_limit) * (1.0 + max(0.0, override_ratio) if allow_override else 1.0)
    order = sorted(items, key=lambda i: (-_risk_rank(i.get("risk_level")),
                                         -float(i.get("unit_cost_total") or 0)))
    committed = 0.0
    truncated: list[dict] = []
    warnings: list[str] = []
    for item in order:
        unit_total = float(item.get("unit_cost_total") or 0.0)
        qty = int(item.get("suggested_qty") or 0)
        cost = qty * unit_total
        remaining = ceiling - committed
        if cost <= remaining:
            committed += cost
            continue
        affordable = int(remaining // unit_total) if unit_total > 0 else 0
        item["suggested_qty"] = max(0, affordable)
        item["suggested_amount"] = round(max(0, affordable) * unit_total, 2)
        item["budget_truncated_from"] = qty
        truncated.append({"sku_id": item.get("sku_id"), "before": qty, "after": max(0, affordable),
                          "note": "预算不足，按风险优先级截断"})
        committed += max(0, affordable) * unit_total
    if truncated:
        warnings.append(WARN_BUDGET_LIMITED)
    return BudgetOutcome(True, float(budget_limit), committed, truncated, warnings,
                         over_budget=committed > float(budget_limit))


def _risk_rank(level: str | None) -> int:
    return {"HIGH": 3, "MEDIUM": 2, "LOW": 1}.get(level or "", 0)
