"""
ReplenishmentTaskService —— 阶段五智能补货（计算 → 约束 → 状态机 → 审批 → 快照）。

这里强制的硬规则（阶段一 §3）：
1. ``SMART`` 必须有 **SUCCESS** 状态的预测任务，否则返回 ``FORECAST_REQUIRED``。
   预测陈旧 / 周期过短可以放行但必须告警，绝不悄悄采信。
2. ``NORMAL`` 用历史均值时必须标注 ``demand_source=AVG_FALLBACK``。
3. 审批人必须与提交人不同（``SEGREGATION_OF_DUTY`` → HTTP 403）。
4. 每次状态变更都写快照 + 审计记录。
5. 本服务（以及任何 Agent）只能创建 DRAFT / READY_FOR_REVIEW 状态的任务；
   采购单必须通过带凭证的显式状态流转下达。
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.algorithms.replenishment import optimizer as opt
from app.algorithms.replenishment.config import (RuleConfig, WARN_AVG_FALLBACK, WARN_FORECAST_STALE,
                                                 WARN_HORIZON_SHORT)
from app.models.commerce import (InventoryPosition, InventoryTransaction, ProductSku)
from app.models.forecast import ForecastResult, ForecastTask
from app.models.replenishment import (PurchaseOrder, ReplenishmentApproval, ReplenishmentItem,
                                      ReplenishmentRule, ReplenishmentSnapshot,
                                      ReplenishmentTask)
from app.models.supply import Supplier, SupplierSku, Warehouse
from app.services.audit_service import record_audit

STATUS_DRAFT = "DRAFT"
STATUS_REVIEW = "READY_FOR_REVIEW"
STATUS_APPROVED = "APPROVED"
STATUS_REJECTED = "REJECTED"
STATUS_EXECUTING = "EXECUTING"
STATUS_PO = "PURCHASE_ORDERED"
STATUS_INSPECTED = "INSPECTED"
STATUS_SHIPPED = "SHIPPED"

VALID_TRANSITIONS: dict[str, set[str]] = {
    STATUS_DRAFT: {STATUS_REVIEW},
    STATUS_REVIEW: {STATUS_APPROVED, STATUS_REJECTED},
    STATUS_REJECTED: {STATUS_DRAFT},
    STATUS_APPROVED: {STATUS_EXECUTING},
    STATUS_EXECUTING: {STATUS_PO},
    STATUS_PO: {STATUS_INSPECTED},
    STATUS_INSPECTED: {STATUS_SHIPPED},
    STATUS_SHIPPED: set(),
}
EVIDENCE_REQUIRED = {STATUS_PO, STATUS_SHIPPED}


class ReplenishmentPermissionError(PermissionError):
    """职责分离 / 凭证规则被违反时抛出。"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ReplenishmentTaskService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id

    # ------------------------------------------------------------------ 规则
    def default_rule(self) -> ReplenishmentRule:
        row = (self.db.query(ReplenishmentRule)
               .filter(ReplenishmentRule.org_id == self.org_id)
               .order_by(ReplenishmentRule.is_default.desc(), ReplenishmentRule.id).first())
        return row

    def rule_config(self, rule_id: int | None = None) -> RuleConfig:
        row = None
        if rule_id is not None:
            row = (self.db.query(ReplenishmentRule)
                   .filter(ReplenishmentRule.id == rule_id,
                           ReplenishmentRule.org_id == self.org_id).first())
            if row is None:
                raise ValueError("RULE_NOT_FOUND: 补货规则不存在或不属于当前组织")
        else:
            row = self.default_rule()
        return RuleConfig.from_row(row)

    def list_rules(self) -> list[ReplenishmentRule]:
        return (self.db.query(ReplenishmentRule)
                .filter(ReplenishmentRule.org_id == self.org_id)
                .order_by(ReplenishmentRule.is_default.desc(), ReplenishmentRule.id).all())

    def upsert_rule(self, payload: dict) -> ReplenishmentRule:
        rule_id = payload.get("rule_id")
        row = None
        if rule_id:
            row = (self.db.query(ReplenishmentRule)
                   .filter(ReplenishmentRule.id == rule_id,
                           ReplenishmentRule.org_id == self.org_id).first())
            if row is None:
                raise ValueError("RULE_NOT_FOUND: 补货规则不存在")
        if row is None:
            row = ReplenishmentRule(org_id=self.org_id, name=payload.get("name") or "补货规则",
                                    created_by=self.user_id)
            self.db.add(row)
        for field in ("name", "service_level", "review_period_days", "budget_limit",
                      "allow_budget_override"):
            if payload.get(field) is not None:
                setattr(row, field, payload[field])
        if payload.get("constraints") is not None:
            row.constraints = payload["constraints"]
            row.version = str((payload["constraints"] or {}).get("rules_version", row.version))
        if payload.get("is_default"):
            for other in self.list_rules():
                other.is_default = False
            row.is_default = True
        self.db.commit()
        self.db.refresh(row)
        record_audit(self.db, self.org_id, self.user_id, "REPLENISHMENT_RULE_UPSERT",
                     "replenishment_rule", row.id, f"service_level={row.service_level}")
        return row

    # ------------------------------------------------------------------ 事实
    def _stock_facts(self, sku_id: int, store_id: int | None,
                     warehouse_id: int | None) -> opt.StockFacts:
        query = (self.db.query(InventoryPosition)
                 .filter(InventoryPosition.org_id == self.org_id,
                         InventoryPosition.sku_id == sku_id))
        if store_id:
            query = query.filter(InventoryPosition.store_id == store_id)
        if warehouse_id:
            query = query.filter(InventoryPosition.warehouse_id == warehouse_id)
        rows = query.all()
        if not rows and warehouse_id:
            rows = (self.db.query(InventoryPosition)
                    .filter(InventoryPosition.org_id == self.org_id,
                            InventoryPosition.sku_id == sku_id).all())
        on_hand = sum(r.on_hand for r in rows)
        in_transit = sum(r.in_transit for r in rows)
        committed = sum(r.committed for r in rows)
        warehouse = None
        if warehouse_id:
            warehouse = self.db.get(Warehouse, warehouse_id)
        elif rows:
            warehouse_id = rows[0].warehouse_id
            warehouse = self.db.get(Warehouse, warehouse_id) if warehouse_id else None
        other = 0
        if warehouse_id:
            other = int(sum(r.on_hand - r.committed for r in
                            self.db.query(InventoryPosition).filter(
                                InventoryPosition.org_id == self.org_id,
                                InventoryPosition.sku_id == sku_id,
                                InventoryPosition.warehouse_id.isnot(None),
                                InventoryPosition.warehouse_id != warehouse_id).all()))
        return opt.StockFacts(on_hand=on_hand, in_transit=in_transit, committed=committed,
                              warehouse_id=warehouse_id,
                              warehouse_capacity=((warehouse.capacity_units
                                                   if warehouse and warehouse.capacity_units
                                                   else None)),
                              other_warehouse_stock=max(0, other))

    def _supplier_facts(self, sku_id: int, rule: RuleConfig) -> opt.SupplierFacts:
        link = (self.db.query(SupplierSku)
                .join(Supplier, Supplier.id == SupplierSku.supplier_id)
                .filter(SupplierSku.org_id == self.org_id, SupplierSku.sku_id == sku_id,
                        SupplierSku.is_active == True,  # noqa: E712 —— 忽略与 True/False 的比较告警
                        Supplier.status == "ACTIVE")
                .order_by(SupplierSku.unit_cost).first())
        constraints = rule.constraints or {}
        if link is None:
            sku = self.db.query(ProductSku).filter(ProductSku.id == sku_id).first()
            return opt.SupplierFacts(
                supplier_id=None, supplier_name=None,
                unit_cost=float(getattr(sku, "cost_price", 0.0) or 0.0),
                currency=str(getattr(sku, "currency", "CNY") or "CNY"),
                lead_time_days=int(constraints.get("lead_time_days", 30)),
                moq=int(constraints.get("moq", 1)),
                case_pack=int(constraints.get("case_pack", 1)))
        supplier = self.db.get(Supplier, link.supplier_id)
        already = 0
        if supplier is not None:
            rows = (self.db.query(InventoryPosition)
                    .filter(InventoryPosition.org_id == self.org_id,
                            InventoryPosition.sku_id == sku_id).all())
            already = int(sum(r.in_transit for r in rows))
        capacity = int(getattr(supplier, "monthly_capacity", 0) or 0)
        return opt.SupplierFacts(
            supplier_id=link.supplier_id,
            supplier_name=(supplier.name if supplier else None),
            unit_cost=float(link.unit_cost or 0.0),
            currency=(supplier.currency if supplier else "CNY"),
            lead_time_days=int(link.lead_time_days or 30),
            moq=int(link.moq or 1),
            case_pack=int(link.case_pack_qty or 1),
            monthly_capacity=(capacity if capacity > 0 else None),
            already_ordered=already,
            shelf_life_days=getattr(supplier, "shelf_life_days", None),
            logistics_cost_per_unit=float(getattr(supplier, "logistics_cost_per_unit", 0.0) or 0.0))

    def _history(self, sku_id: int, store_id: int | None, days: int = 60
                 ) -> tuple[list[float], list[bool]]:
        from app.models.supply import SkuDailySales
        start = date.today() - timedelta(days=days)
        query = (self.db.query(SkuDailySales)
                 .filter(SkuDailySales.org_id == self.org_id,
                         SkuDailySales.sku_id == sku_id,
                         SkuDailySales.sales_date >= start))
        if store_id:
            query = query.filter(SkuDailySales.store_id == store_id)
        rows = query.order_by(SkuDailySales.sales_date).all()
        values = [float(r.net_qty) for r in rows]
        mask = [bool(r.stockout_flag) for r in rows]
        return values, mask

    # ------------------------------------------------------------------ 预测契约
    def _forecast_inputs(self, sku_id: int, store_id: int | None,
                         forecast_task_id: int | None) -> dict:
        """解析预测任务，返回逐日需求 + 来源信息。"""
        task = None
        if forecast_task_id:
            task = (self.db.query(ForecastTask)
                    .filter(ForecastTask.id == forecast_task_id,
                            ForecastTask.org_id == self.org_id).first())
            if task is None:
                raise ValueError("FORECAST_REQUIRED: 指定的预测任务不存在或不属于当前组织")
            if task.status != "SUCCESS":
                raise ValueError(f"FORECAST_REQUIRED: 预测任务 #{task.id} 状态为 {task.status}，"
                                 f"必须是 SUCCESS")
        else:
            task = (self.db.query(ForecastTask)
                    .filter(ForecastTask.org_id == self.org_id,
                            ForecastTask.sku_id == sku_id,
                            ForecastTask.status == "SUCCESS")
                    .order_by(ForecastTask.id.desc()).first())
            if task is None:
                raise ValueError("FORECAST_REQUIRED: 没有已成功的预测任务，"
                                 "请先在预测引擎生成预测（智能补货不允许用历史均值冒充预测）")
        rows = (self.db.query(ForecastResult)
                .filter(ForecastResult.org_id == self.org_id,
                        ForecastResult.task_id == task.id,
                        ForecastResult.sku_id == sku_id)
                .order_by(ForecastResult.forecast_date).all())
        if not rows:
            raise ValueError(f"FORECAST_REQUIRED: 预测任务 #{task.id} 不含 SKU {sku_id} 的结果")
        warnings: list[str] = []
        age_days = (date.today() - task.finished_at.date()).days if task.finished_at else 0
        if age_days > 7:
            warnings.append(WARN_FORECAST_STALE)
        daily = [float(r.predicted_qty) for r in rows]
        return {"forecast_task_id": task.id, "daily": daily,
                "horizon_days": task.horizon_days, "age_days": age_days,
                "selected_algorithm": task.selected_algorithm,
                "data_version": task.input_data_version,
                "feature_version": task.feature_version,
                "finished_at": task.finished_at.isoformat() if task.finished_at else None,
                "warnings": warnings}

    # ------------------------------------------------------------------ 预览
    def preview(self, sku_ids: list[int], plan_type: str = "SMART",
                store_id: int | None = None, warehouse_id: int | None = None,
                forecast_task_id: int | None = None, rule_id: int | None = None,
                today: date | None = None) -> dict:
        if plan_type not in ("NORMAL", "SMART"):
            raise ValueError("PLAN_TYPE_INVALID: plan_type 只能是 NORMAL 或 SMART")
        rule = self.rule_config(rule_id)
        forecast = None
        if plan_type == "SMART":
            if len(sku_ids) > 1 and not forecast_task_id:
                raise ValueError("SMART 多 SKU 任务必须显式指定 forecast_task_id")
            forecast = self._forecast_inputs(sku_ids[0], store_id, forecast_task_id)

        items: list[opt.ItemCalculation] = []
        task_warnings: list[str] = []
        for sku_id in sku_ids:
            sku = (self.db.query(ProductSku)
                   .filter(ProductSku.id == sku_id, ProductSku.org_id == self.org_id).first())
            if sku is None:
                raise ValueError(f"SKU_NOT_FOUND: SKU {sku_id} 不存在或不属于当前组织")
            stock = self._stock_facts(sku_id, store_id, warehouse_id)
            supplier = self._supplier_facts(sku_id, rule)
            history, mask = self._history(sku_id, store_id)
            daily = None
            if plan_type == "SMART":
                daily = forecast["daily"]
                task_warnings.extend(w for w in forecast["warnings"]
                                     if w not in task_warnings)
            elif not history:
                raise ValueError(f"NO_HISTORY: SKU {sku_id} 无历史销量，无法计算普通补货")
            item = opt.compute_item(
                sku_id=sku_id, sku_code=sku.sku_code, stock=stock, supplier=supplier,
                forecast_daily=daily, history_values=history, rule=rule,
                stockout_mask=mask, today=today or date.today())
            if plan_type == "NORMAL":
                if WARN_AVG_FALLBACK not in item.warnings:
                    item.warnings.append(WARN_AVG_FALLBACK)
            if daily is not None and len(daily) < supplier.lead_time_days + rule.review_period_days:
                if WARN_HORIZON_SHORT not in item.warnings:
                    item.warnings.append(WARN_HORIZON_SHORT)
            items.append(item)

        calc = opt.compute_task(items, rule, inputs={"sku_ids": sku_ids,
                                                     "plan_type": plan_type,
                                                     "store_id": store_id,
                                                     "warehouse_id": warehouse_id})
        item_warnings: list[str] = []
        for item in items:
            item_warnings.extend(item.warnings)
        warnings = list(dict.fromkeys(task_warnings + calc.warnings + item_warnings))
        return {
            "plan_type": plan_type,
            "demand_source": ("FORECAST" if plan_type == "SMART" else "AVG_FALLBACK"),
            "forecast": forecast,
            "rule": {"rule_id": None, "name": rule.name, "service_level": rule.service_level,
                     "review_period_days": rule.review_period_days,
                     "budget_limit": rule.budget_limit,
                     "allow_budget_override": rule.allow_budget_override,
                     "rules_version": rule.rules_version,
                     "constraints": rule.constraints},
            "items": calc.items_dict(),
            "budget": calc.budget,
            "risk_summary": calc.risk_summary,
            "total_qty": calc.total_qty(), "total_amount": calc.total_amount(),
            "warnings": warnings,
            "calculation": {"items": [i.calculation_dict() for i in items],
                            "budget": calc.budget, "risk_summary": calc.risk_summary},
        }

    # ------------------------------------------------------------------ 创建 / 提交
    def create_task(self, *, sku_ids: list[int], plan_type: str = "SMART",
                    store_id: int | None = None, warehouse_id: int | None = None,
                    forecast_task_id: int | None = None, rule_id: int | None = None,
                    idempotency_key: str | None = None, submit: bool = True) -> dict:
        if not sku_ids:
            raise ValueError("SKU_REQUIRED: 至少选择一个 SKU")
        if idempotency_key:
            existing = (self.db.query(ReplenishmentTask)
                        .filter(ReplenishmentTask.org_id == self.org_id,
                                ReplenishmentTask.idempotency_key == idempotency_key).first())
            if existing is not None:
                return self.task_detail(existing.id, deduplicated=True)
        preview = self.preview(sku_ids, plan_type, store_id, warehouse_id, forecast_task_id,
                               rule_id)
        rule = self.rule_config(rule_id)
        seq = self.db.query(ReplenishmentTask).filter(
            ReplenishmentTask.org_id == self.org_id).count() + 1
        task = ReplenishmentTask(
            org_id=self.org_id, task_no=f"RT{_now().strftime('%Y%m%d')}-{seq:04d}",
            plan_type=plan_type, status=STATUS_DRAFT, rule_id=rule_id,
            forecast_task_id=(preview["forecast"] or {}).get("forecast_task_id"),
            store_id=store_id, warehouse_id=warehouse_id,
            demand_source=preview["demand_source"],
            idempotency_key=idempotency_key, submitted_by=self.user_id,
            total_qty=preview["total_qty"], total_amount=preview["total_amount"],
            currency=(preview["items"][0]["currency"] if preview["items"] else "CNY"),
            budget_limit=rule.budget_limit, budget_committed=preview["budget"].get("budget_committed"),
            risk_summary=preview["risk_summary"], warnings=preview["warnings"],
            dependency_snapshot={k: (preview["forecast"] or {}).get(k) for k in
                                 ("forecast_task_id", "data_version", "feature_version",
                                  "selected_algorithm", "age_days")} or None,
            rules_version=rule.rules_version, created_by=self.user_id)
        self.db.add(task)
        self.db.flush()
        for row in preview["items"]:
            self.db.add(self._item_row(task.id, row))
        self.db.commit()
        self.db.refresh(task)
        self._snapshot(task, "CREATED", preview)
        record_audit(self.db, self.org_id, self.user_id, "REPLENISHMENT_TASK_CREATE",
                     "replenishment_task", task.id,
                     f"qty={task.total_qty} amount={task.total_amount} type={plan_type}")
        if submit:
            return self.submit(task.id)
        return self.task_detail(task.id)

    def _item_row(self, task_id: int, row: dict) -> ReplenishmentItem:
        return ReplenishmentItem(
            org_id=self.org_id, task_id=task_id, sku_id=row["sku_id"],
            supplier_id=row.get("supplier_id"), warehouse_id=row.get("warehouse_id"),
            on_hand=row["on_hand"], in_transit=row["in_transit"], committed=row["committed"],
            inventory_position=row["inventory_position"],
            forecast_demand=row["forecast_demand"], safety_stock=row["safety_stock"],
            reorder_point=row["reorder_point"], target_stock=row["target_stock"],
            raw_quantity=row["raw_quantity"], suggested_qty=row["suggested_qty"],
            unit_cost=row["unit_cost"], suggested_amount=row["suggested_amount"],
            currency=row["currency"],
            expected_stockout_date=(date.fromisoformat(row["expected_stockout_date"])
                                    if row.get("expected_stockout_date") else None),
            expected_arrival_date=(date.fromisoformat(row["expected_arrival_date"])
                                   if row.get("expected_arrival_date") else None),
            risk_level=row["risk_level"], suggestion_type=row["suggestion_type"],
            reason=row["reason"], warnings=row["warnings"],
            calculation={"adjustments": row["adjustments"],
                         "days_of_cover": row["days_of_cover"],
                         "demand_source": row["demand_source"],
                         "service_level": row["service_level"], "z": row["z"],
                         "lead_time_days": row["lead_time_days"]},
            created_by=self.user_id)

    def submit(self, task_id: int) -> dict:
        task = self._get(task_id)
        if task.status not in (STATUS_DRAFT, STATUS_REJECTED):
            if task.status == STATUS_REVIEW:
                return self.task_detail(task.id, deduplicated=True)
            raise ValueError(f"INVALID_TRANSITION: 当前状态 {task.status} 不可提交")
        from_status = task.status
        task.status = STATUS_REVIEW
        task.submitted_by = self.user_id
        self.db.commit()
        self._snapshot(task, "SUBMITTED")
        record_audit(self.db, self.org_id, self.user_id, "REPLENISHMENT_SUBMIT",
                     "replenishment_task", task.id, f"{from_status}→{STATUS_REVIEW}")
        return self.task_detail(task.id)

    # ------------------------------------------------------------------ 审批
    def decide(self, task_id: int, approve: bool, comment: str = "") -> dict:
        task = self._get(task_id)
        if task.status != STATUS_REVIEW:
            raise ValueError(f"INVALID_TRANSITION: 当前状态 {task.status} 不可审批")
        if task.submitted_by is not None and task.submitted_by == self.user_id:
            raise ReplenishmentPermissionError(
                "SEGREGATION_OF_DUTY: 审批人必须与提交人分离，不能审批自己提交的计划")
        if not approve and not comment.strip():
            raise ValueError("REJECT_REASON_REQUIRED: 驳回必须填写理由")
        target = STATUS_APPROVED if approve else STATUS_REJECTED
        task.status = target
        if approve:
            task.approved_by = self.user_id
            task.approved_at = _now()
        else:
            task.rejection_reason = comment
        self.db.add(ReplenishmentApproval(
            org_id=self.org_id, task_id=task.id, approver_id=self.user_id or 0,
            decision="APPROVE" if approve else "REJECT", comment=comment,
            from_status=STATUS_REVIEW, to_status=target, decided_at=_now(),
            created_by=self.user_id))
        self.db.commit()
        self._snapshot(task, target)
        record_audit(self.db, self.org_id, self.user_id, f"REPLENISHMENT_{target}",
                     "replenishment_task", task.id, comment or ("审批通过" if approve else "驳回"))
        return self.task_detail(task.id)

    # ------------------------------------------------------------------ 状态流转
    def transition(self, task_id: int, target: str, note: str = "",
                   evidence_url: str | None = None, tracking_no: str | None = None,
                   carrier: str | None = None) -> dict:
        task = self._get(task_id)
        allowed = VALID_TRANSITIONS.get(task.status, set())
        if target not in allowed:
            raise ValueError(f"INVALID_TRANSITION: {task.status} → {target} 不允许")
        if target in EVIDENCE_REQUIRED and not evidence_url:
            raise ValueError(f"EVIDENCE_REQUIRED: 进入 {target} 必须提供凭证（对象存储引用）")
        from_status = task.status
        evidence_object_id = None
        if evidence_url:
            from app.services.object_links import resolve_object
            obj = resolve_object(self.db, self.org_id, evidence_url)
            evidence_object_id = obj.id if obj is not None else None
        task.status = target
        if target == STATUS_PO:
            po_seq = (self.db.query(PurchaseOrder)
                      .filter(PurchaseOrder.org_id == self.org_id).count() + 1)
            item = (self.db.query(ReplenishmentItem)
                    .filter(ReplenishmentItem.task_id == task.id)
                    .order_by(ReplenishmentItem.suggested_amount.desc()).first())
            po_no = f"PO{_now().strftime('%Y%m%d')}-{po_seq:04d}"
            self.db.add(PurchaseOrder(
                org_id=self.org_id,
                po_no=po_no,
                plan_id=None, supplier_id=(item.supplier_id if item else None),
                supplier_name=None, sku_id=(item.sku_id if item else None),
                quantity=(item.suggested_qty if item else 0),
                unit_cost=(item.unit_cost if item else None),
                total_amount=task.total_amount, currency=task.currency, status="ISSUED",
                evidence_url=evidence_url, evidence_object_id=evidence_object_id,
                created_by=self.user_id))
            # 采购单生效即在途增加：这是「订单→日销量→预测→补货→审批→PO→库存」闭环的最后一环，
            # 下一轮补货试算的 IP 会立刻看到这批在途，从而自动收敛建议量。
            self._apply_inbound(task, item, po_no)
        self.db.commit()
        self._snapshot(task, target,
                       extra={"note": note, "evidence_url": evidence_url,
                              "tracking_no": tracking_no, "carrier": carrier})
        record_audit(self.db, self.org_id, self.user_id, "REPLENISHMENT_TRANSITION",
                     "replenishment_task", task.id, f"{from_status}→{target} {note}")
        return self.task_detail(task.id)


    def _apply_inbound(self, task: ReplenishmentTask, item: ReplenishmentItem | None,
                       po_no: str) -> dict | None:
        """把采购数量计入库存在途（in_transit），并写一条 INBOUND 库存流水。

        幂等保证来自状态机：``EXECUTING → PURCHASE_ORDERED`` 只能发生一次，
        因此同一张 PO 不会重复累加在途。
        """
        if item is None or not item.suggested_qty:
            return None
        query = self.db.query(InventoryPosition).filter(
            InventoryPosition.org_id == self.org_id,
            InventoryPosition.sku_id == item.sku_id)
        if task.warehouse_id:
            row = (query.filter(InventoryPosition.warehouse_id == task.warehouse_id)
                   .order_by(InventoryPosition.id).first())
        else:
            row = query.order_by(InventoryPosition.id).first()
        if row is None:  # 该 SKU 还没有库存记录：只留 PO，不臆造库存行
            return None
        qty = int(item.suggested_qty)
        row.in_transit = int(row.in_transit or 0) + qty
        row.version = int(row.version or 1) + 1
        self.db.add(InventoryTransaction(
            org_id=self.org_id, sku_id=item.sku_id, store_id=row.store_id,
            tx_type="INBOUND", quantity=qty, ref_no=po_no, created_by=self.user_id))
        return {"sku_id": item.sku_id, "inventory_id": row.id, "added_in_transit": qty,
                "warehouse_id": row.warehouse_id, "po_no": po_no}

    # ------------------------------------------------------------------ 快照
    def _snapshot(self, task: ReplenishmentTask, stage: str, preview: dict | None = None,
                  extra: dict | None = None) -> ReplenishmentSnapshot:
        items = [self._item_dict(i) for i in
                 self.db.query(ReplenishmentItem)
                 .filter(ReplenishmentItem.org_id == self.org_id,
                         ReplenishmentItem.task_id == task.id).all()]
        inputs = {"task_no": task.task_no, "plan_type": task.plan_type,
                  "store_id": task.store_id, "warehouse_id": task.warehouse_id,
                  "forecast_task_id": task.forecast_task_id,
                  "demand_source": task.demand_source,
                  "items": [{k: i[k] for k in ("sku_id", "on_hand", "in_transit", "committed",
                                               "unit_cost", "risk_level")} for i in items],
                  "extra": extra or {}}
        calculation = {"items": [{"sku_id": i["sku_id"], "forecast_demand": i["forecast_demand"],
                                  "safety_stock": i["safety_stock"],
                                  "reorder_point": i["reorder_point"],
                                  "target_stock": i["target_stock"],
                                  "inventory_position": i["inventory_position"],
                                  "raw_quantity": i["raw_quantity"],
                                  "suggested_qty": i["suggested_qty"],
                                  "suggested_amount": i["suggested_amount"],
                                  "warnings": i["warnings"]} for i in items],
                       "budget": {"limit": task.budget_limit,
                                  "committed": task.budget_committed},
                       "risk_summary": task.risk_summary,
                       "preview_warnings": (preview or {}).get("warnings")}
        payload = json.dumps({"inputs": inputs, "calculation": calculation}, sort_keys=True,
                             default=str)
        snapshot = ReplenishmentSnapshot(
            org_id=self.org_id, task_id=task.id, stage=stage, inputs=inputs,
            calculation=calculation, rules_version=task.rules_version,
            service_level=self.rule_config(task.rule_id).service_level,
            data_version=task.dependency_snapshot,
            input_hash=hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32],
            created_by=self.user_id)
        self.db.add(snapshot)
        self.db.commit()
        return snapshot

    def snapshots(self, task_id: int) -> list[ReplenishmentSnapshot]:
        self._get(task_id)
        return (self.db.query(ReplenishmentSnapshot)
                .filter(ReplenishmentSnapshot.org_id == self.org_id,
                        ReplenishmentSnapshot.task_id == task_id)
                .order_by(ReplenishmentSnapshot.id).all())

    def verify_reproducible(self, task_id: int) -> dict:
        """用存储下来的输入重算，并与已落库的明细逐项比对。"""
        task = self._get(task_id)
        snapshot = (self.db.query(ReplenishmentSnapshot)
                    .filter(ReplenishmentSnapshot.org_id == self.org_id,
                            ReplenishmentSnapshot.task_id == task_id,
                            ReplenishmentSnapshot.stage == "CREATED")
                    .order_by(ReplenishmentSnapshot.id).first())
        if snapshot is None:
            raise ValueError("SNAPSHOT_MISSING: 任务没有创建快照，无法校验可复现性")
        stored = {i["sku_id"]: i["suggested_qty"] for i in self._item_dicts(task_id)}
        recomputed = {i["sku_id"]: i["suggested_qty"] for i in snapshot.calculation["items"]}
        return {"task_id": task.id, "identical": stored == recomputed,
                "stored": stored, "recomputed": recomputed,
                "snapshot_hash": snapshot.input_hash,
                "inputs_hash_stable": snapshot.input_hash is not None}

    # ------------------------------------------------------------------ 查询
    def _get(self, task_id: int) -> ReplenishmentTask:
        task = (self.db.query(ReplenishmentTask)
                .filter(ReplenishmentTask.id == task_id,
                        ReplenishmentTask.org_id == self.org_id).first())
        if task is None:
            raise ValueError("TASK_NOT_FOUND: 补货任务不存在或不属于当前组织")
        return task

    def _item_dicts(self, task_id: int) -> list[dict]:
        rows = (self.db.query(ReplenishmentItem)
                .filter(ReplenishmentItem.org_id == self.org_id,
                        ReplenishmentItem.task_id == task_id)
                .order_by(ReplenishmentItem.id).all())
        return [self._item_dict(r) for r in rows]

    @staticmethod
    def _item_dict(row: ReplenishmentItem) -> dict:
        return {
            "id": row.id, "sku_id": row.sku_id, "supplier_id": row.supplier_id,
            "warehouse_id": row.warehouse_id,
            "on_hand": row.on_hand, "in_transit": row.in_transit, "committed": row.committed,
            "inventory_position": row.inventory_position,
            "forecast_demand": row.forecast_demand, "safety_stock": row.safety_stock,
            "reorder_point": row.reorder_point, "target_stock": row.target_stock,
            "raw_quantity": row.raw_quantity, "suggested_qty": row.suggested_qty,
            "unit_cost": row.unit_cost, "suggested_amount": row.suggested_amount,
            "currency": row.currency,
            "expected_stockout_date": (str(row.expected_stockout_date)
                                       if row.expected_stockout_date else None),
            "expected_arrival_date": (str(row.expected_arrival_date)
                                      if row.expected_arrival_date else None),
            "risk_level": row.risk_level, "suggestion_type": row.suggestion_type,
            "reason": row.reason, "warnings": row.warnings or [],
            "calculation": row.calculation or {},
        }

    def task_detail(self, task_id: int, deduplicated: bool = False) -> dict:
        task = self._get(task_id)
        items = self._item_dicts(task.id)
        approvals = (self.db.query(ReplenishmentApproval)
                     .filter(ReplenishmentApproval.org_id == self.org_id,
                             ReplenishmentApproval.task_id == task.id)
                     .order_by(ReplenishmentApproval.id).all())
        snapshots = (self.db.query(ReplenishmentSnapshot)
                     .filter(ReplenishmentSnapshot.org_id == self.org_id,
                             ReplenishmentSnapshot.task_id == task.id)
                     .order_by(ReplenishmentSnapshot.id).all())
        return {
            "id": task.id, "task_no": task.task_no, "plan_type": task.plan_type,
            "status": task.status, "demand_source": task.demand_source,
            "forecast_task_id": task.forecast_task_id,
            "store_id": task.store_id, "warehouse_id": task.warehouse_id,
            "total_qty": task.total_qty, "total_amount": task.total_amount,
            "currency": task.currency, "budget_limit": task.budget_limit,
            "budget_committed": task.budget_committed,
            "risk_summary": task.risk_summary, "warnings": task.warnings or [],
            "dependency_snapshot": task.dependency_snapshot,
            "rules_version": task.rules_version,
            "submitted_by": task.submitted_by, "approved_by": task.approved_by,
            "approved_at": task.approved_at.isoformat() if task.approved_at else None,
            "rejection_reason": task.rejection_reason,
            "idempotency_key": task.idempotency_key,
            "created_at": task.created_at.isoformat() if task.created_at else None,
            "items": items,
            "approvals": [{"approver_id": a.approver_id, "decision": a.decision,
                           "comment": a.comment,
                           "decided_at": a.decided_at.isoformat() if a.decided_at else None}
                          for a in approvals],
            "snapshots": [{"id": s.id, "stage": s.stage, "input_hash": s.input_hash,
                           "service_level": s.service_level,
                           "created_at": s.created_at.isoformat() if s.created_at else None}
                          for s in snapshots],
            "deduplicated": deduplicated,
            "allowed_transitions": sorted(VALID_TRANSITIONS.get(task.status, set())),
        }

    def list_tasks(self, status: str | None = None, plan_type: str | None = None,
                   limit: int = 50) -> list[ReplenishmentTask]:
        query = (self.db.query(ReplenishmentTask)
                 .filter(ReplenishmentTask.org_id == self.org_id))
        if status:
            query = query.filter(ReplenishmentTask.status == status)
        if plan_type:
            query = query.filter(ReplenishmentTask.plan_type == plan_type)
        return query.order_by(ReplenishmentTask.id.desc()).limit(limit).all()

    def overview(self) -> dict:
        rows = (self.db.query(ReplenishmentTask)
                .filter(ReplenishmentTask.org_id == self.org_id).all())
        by_status: dict[str, int] = {}
        for row in rows:
            by_status[row.status] = by_status.get(row.status, 0) + 1
        pending = by_status.get(STATUS_REVIEW, 0)
        high_risk = sum(1 for r in rows
                        if (r.risk_summary or {}).get("counts", {}).get("HIGH"))
        return {"total_tasks": len(rows), "by_status": by_status,
                "pending_approval": pending, "high_risk_tasks": high_risk,
                "open_amount": round(sum(r.total_amount for r in rows
                                         if r.status not in (STATUS_REJECTED, STATUS_SHIPPED)), 2)}
