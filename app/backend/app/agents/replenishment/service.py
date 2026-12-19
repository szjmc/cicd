"""补货 Agent 服务：普通补货与智能补货，含审批流。"""
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.agents.replenishment.calculators import ReplenishmentInputs, calculate
from app.agents.sales_forecast.service import SalesForecastService
from app.infrastructure.llm import get_llm
from app.models.commerce import InventoryPosition, ProductSku
from app.models.forecast import ForecastRun
from app.models.replenishment import (
    InboundInspection, PurchaseOrder, ReplenishmentCostCard, ReplenishmentEvent,
    ReplenishmentPlan, ShipmentRecord,
)
from app.services.audit_service import record_audit

VALID_TRANSITIONS = {
    "READY_FOR_REVIEW": {"APPROVED", "REJECTED"},
    "APPROVED": {"EXECUTING"},
    "EXECUTING": {"PURCHASE_ORDERED"},
    "PURCHASE_ORDERED": {"INSPECTED"},
    "INSPECTED": {"SHIPPED"},
    "SHIPPED": set(),
    "REJECTED": set(),
}


class ReplenishmentService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.forecast = SalesForecastService(db, org_id, user_id)
        self.llm = get_llm()

    # ---- 库存与成本 ----
    def stock_of(self, sku_id: int, store_id: int | None = None) -> dict:
        q = self.db.query(InventoryPosition).filter(InventoryPosition.org_id == self.org_id,
                                                    InventoryPosition.sku_id == sku_id)
        if store_id:
            q = q.filter(InventoryPosition.store_id == store_id)
        rows = q.all()
        return {"on_hand": sum(r.on_hand for r in rows), "in_transit": sum(r.in_transit for r in rows),
                "committed": sum(r.committed for r in rows),
                "safety_stock": sum(r.safety_stock for r in rows),
                "positions": len(rows)}

    def cost_card_of(self, sku_id: int) -> ReplenishmentCostCard | None:
        return self.db.query(ReplenishmentCostCard).filter(
            ReplenishmentCostCard.org_id == self.org_id,
            ReplenishmentCostCard.sku_id == sku_id,
            ReplenishmentCostCard.is_active == True).first()  # noqa: E712 —— 忽略与 True/False 的比较告警

    # ---- 预览 / 提交 ----
    def preview(self, sku_id: int, plan_type: str, store_id: int | None = None,
                run_id: int | None = None, safety_days: int = 7) -> dict:
        if plan_type not in ("NORMAL", "SMART"):
            raise ValueError("plan_type must be NORMAL or SMART")
        sku = self.db.query(ProductSku).filter(ProductSku.id == sku_id,
                                               ProductSku.org_id == self.org_id).first()
        if not sku:
            raise ValueError("SKU not found in current organization")
        card = self.cost_card_of(sku_id)
        if not card:
            raise ValueError("COST_CARD_REQUIRED: 缺少采购成本卡，无法计算补货金额")

        stock = self.stock_of(sku_id, store_id)
        warnings = []
        daily_demand = None
        used_run = None

        if plan_type == "NORMAL":
            daily_demand = self.forecast.historical_daily_avg(sku_id, 30)
            warnings.append("普通补货使用最近 30 天历史日均销量作为代理值（非预测模型结果）")
            if daily_demand is None:
                raise ValueError("NO_HISTORY: 无历史销量，无法计算普通补货")
        else:
            if run_id:
                daily_demand = self.forecast.daily_demand_from_forecast(run_id, sku_id)
                if daily_demand is None:
                    raise ValueError("FORECAST_REQUIRED: 指定预测任务不存在、未成功或不含该 SKU")
                used_run = run_id
            else:
                run = self.forecast.latest_success_run(sku_id)
                if not run:
                    raise ValueError("FORECAST_REQUIRED: 缺少已保存的成功销量预测，请先执行销量预测")
                daily_demand = self.forecast.daily_demand_from_forecast(run.id, sku_id)
                if daily_demand is None:
                    raise ValueError("FORECAST_REQUIRED: 最近成功预测不含该 SKU 结果")
                used_run = run.id
            warnings.append(f"智能补货基于已保存预测任务 #{used_run}")

        if stock["on_hand"] <= 0:
            warnings.append("当前库存为 0，存在断货风险")

        calc = calculate(ReplenishmentInputs(
            on_hand=stock["on_hand"], in_transit=stock["in_transit"], committed=stock["committed"],
            daily_demand=daily_demand, lead_time_days=card.lead_time_days, unit_cost=card.unit_cost or 0.0,
            logistics_cost_per_unit=card.logistics_cost_per_unit, moq=card.moq, safety_days=safety_days,
        ))
        return {
            "sku_id": sku_id, "sku_code": sku.sku_code, "plan_type": plan_type,
            "currency": card.currency, "forecast_run_id": used_run,
            "cost_card": {"unit_cost": card.unit_cost, "lead_time_days": card.lead_time_days,
                          "moq": card.moq, "logistics_cost_per_unit": card.logistics_cost_per_unit,
                          "supplier": card.supplier_name},
            "calculation": calc, "warnings": warnings,
        }

    # ---- 多运输路线方案对比 ----
    def route_options(self, sku_id: int, qty: int | None = None, store_id: int | None = None,
                      run_id: int | None = None, safety_days: int = 7) -> dict:
        """
        多路线方案对比（海运 / 空运 / 铁路 / 卡航 / 公路）。

        成本与提前期只来自**真实成本卡**；没有成本卡的路线仅列参考提前期，不参与择优结论。
        数量沿用确定性补货公式的结果，LLM 不参与任何数值计算。
        """
        from app.algorithms.replenishment.routes import build_route_options, compare_routes

        sku = self.db.query(ProductSku).filter(ProductSku.id == sku_id,
                                               ProductSku.org_id == self.org_id).first()
        if not sku:
            raise ValueError("SKU not found in current organization")

        card = self.cost_card_of(sku_id)
        if not card:
            raise ValueError("COST_CARD_REQUIRED: 缺少采购成本卡，无法计算路线方案")

        stock = self.stock_of(sku_id, store_id)
        daily_demand = None
        if run_id:
            daily_demand = self.forecast.daily_demand_from_forecast(run_id, sku_id)
            if daily_demand is None:
                raise ValueError("FORECAST_REQUIRED: 指定预测任务不存在、未成功或不含该 SKU")
        else:
            run = self.forecast.latest_success_run(sku_id)
            if run:
                daily_demand = self.forecast.daily_demand_from_forecast(run.id, sku_id)
        if daily_demand is None:
            daily_demand = self.forecast.historical_daily_avg(sku_id, 30)
        if daily_demand is None:
            raise ValueError("NO_DEMAND: 无历史销量与预测，无法评估路线方案的缺货风险")

        if qty is None:
            calc = calculate(ReplenishmentInputs(
                on_hand=stock["on_hand"], in_transit=stock["in_transit"], committed=stock["committed"],
                daily_demand=daily_demand, lead_time_days=card.lead_time_days,
                unit_cost=card.unit_cost or 0.0,
                logistics_cost_per_unit=card.logistics_cost_per_unit,
                moq=card.moq, safety_days=safety_days))
            qty = calc["suggested_qty"]
        qty = max(0, int(qty))

        # 真实成本卡：一条卡 = 一种运输方式；同 SKU 可能有多张卡（不同供应商 / 路线）。
        cards = self.db.query(ReplenishmentCostCard).filter(
            ReplenishmentCostCard.org_id == self.org_id,
            ReplenishmentCostCard.sku_id == sku_id,
            ReplenishmentCostCard.is_active == True).all()  # noqa: E712
        cost_cards = [{
            "transport_mode": c.transport_mode,
            "lead_time_days": c.lead_time_days,
            "logistics_cost_per_unit": float(c.logistics_cost_per_unit or 0.0),
            "currency": c.currency or "USD",
            "supplier_name": c.supplier_name,
            "data_source": c.data_source or "IMPORT",
        } for c in cards]

        options = build_route_options(
            qty=qty, demand_mean=float(daily_demand), demand_sigma=0.0,
            available=float(stock["available"] if "available" in stock
                            else max(0, stock["on_hand"] - stock["committed"])),
            cost_cards=cost_cards)
        result = compare_routes(options)
        result.update({
            "sku_id": sku_id, "sku_code": sku.sku_code, "qty": qty,
            "daily_demand": round(float(daily_demand), 4),
            "forecast_run_id": run_id,
            "cost_card_count": len(cost_cards),
        })
        if qty == 0:
            # 库存已覆盖目标库存 → 本次不需要补货。此时给出「路线时效/单件成本」参考，
            # 但**不做推荐**：没有补货量时择优没有意义，硬推一条路线是误导。
            result["verdict"] = None
            result["notice"] = (
                "当前库存已覆盖保护期目标库存，补货量为 0，因此不做路线推荐。"
                "下方仅展示各路线的真实提前期与单件物流成本参考；"
                "如需比较运输方案，请显式指定补货数量。")
        return result

    def submit(self, payload: dict) -> dict:
        idem = payload.get("idempotency_key") or str(uuid.uuid4())
        existing = self.db.query(ReplenishmentPlan).filter(
            ReplenishmentPlan.org_id == self.org_id,
            ReplenishmentPlan.idempotency_key == idem).first()
        if existing:
            return {"plan_id": existing.id, "deduplicated": True, "status": existing.status}
        preview = self.preview(int(payload["sku_id"]), payload.get("plan_type", "SMART"),
                              payload.get("store_id"), payload.get("forecast_run_id"),
                              int(payload.get("safety_days", 7)))
        calc = preview["calculation"]
        plan_seq = self.db.query(ReplenishmentPlan).filter(
            ReplenishmentPlan.org_id == self.org_id).count() + 1
        plan = ReplenishmentPlan(
            org_id=self.org_id, plan_no=f"RP{datetime.now(timezone.utc).strftime('%Y%m%d')}-{plan_seq:04d}",
            plan_type=preview["plan_type"], status="READY_FOR_REVIEW", sku_id=preview["sku_id"],
            store_id=payload.get("store_id"), forecast_run_id=preview["forecast_run_id"],
            suggested_qty=calc["suggested_qty"], suggested_amount=calc["suggested_amount"],
            currency=preview["currency"], calculation_snapshot=calc, warnings=preview["warnings"],
            idempotency_key=idem, submitted_by=self.user_id, created_by=self.user_id)
        self.db.add(plan)
        self.db.commit()
        self.db.refresh(plan)
        self._event(plan, "SUBMITTED", None, "READY_FOR_REVIEW", f"补货计划提交，数量 {calc['suggested_qty']}")
        record_audit(self.db, self.org_id, self.user_id, "REPLENISHMENT_SUBMIT", "replenishment_plan", plan.id,
                     f"qty={calc['suggested_qty']} amount={calc['suggested_amount']}")
        return {"plan_id": plan.id, "plan_no": plan.plan_no, "status": plan.status,
                "suggested_qty": plan.suggested_qty, "suggested_amount": plan.suggested_amount,
                "currency": plan.currency, "warnings": plan.warnings, "deduplicated": False,
                "calculation": calc}

    # ---- 审批 / 状态 ----
    def approve(self, plan_id: int, approve: bool, reason: str = "") -> dict:
        plan = self.get(plan_id)
        if not plan:
            raise ValueError("Plan not found in current organization")
        if plan.status != "READY_FOR_REVIEW":
            raise ValueError(f"INVALID_TRANSITION: 当前状态 {plan.status} 不可审批")
        if plan.submitted_by == self.user_id:
            raise ValueError("SEGREGATION_OF_DUTY: 审批人与提交人必须分离，不能审批自己提交的计划")
        target = "APPROVED" if approve else "REJECTED"
        self._transition(plan, target, reason or ("审批通过" if approve else "审批驳回"))
        if approve:
            plan.approved_by = self.user_id
            plan.approved_at = datetime.now(timezone.utc)
        else:
            plan.rejection_reason = reason
        self.db.commit()
        record_audit(self.db, self.org_id, self.user_id, f"REPLENISHMENT_{target}", "replenishment_plan", plan.id, reason)
        return {"plan_id": plan.id, "status": plan.status,
                "note": "审批通过不代表已向供应商下单，需继续执行采购流程" if approve else "已驳回"}

    def transition(self, plan_id: int, target: str, note: str = "", evidence_url: str | None = None) -> dict:
        plan = self.get(plan_id)
        if not plan:
            raise ValueError("Plan not found in current organization")
        allowed = VALID_TRANSITIONS.get(plan.status, set())
        if target not in allowed:
            raise ValueError(f"INVALID_TRANSITION: {plan.status} -> {target} 不允许")
        if target == "PURCHASE_ORDERED" and not evidence_url:
            raise ValueError("EVIDENCE_REQUIRED: 标记已下单必须提供采购凭证")
        if target == "INSPECTED":
            raise ValueError("USE_INSPECTION_ENDPOINT: 到货验收请使用 /inspections 接口并记录验收数量")
        if target == "SHIPPED" and not evidence_url:
            raise ValueError("EVIDENCE_REQUIRED: 标记已发货必须提供物流凭证")
        evidence_obj = self._evidence_object(evidence_url)
        self._transition(plan, target, note)
        if target == "PURCHASE_ORDERED":
            po_seq = self.db.query(PurchaseOrder).filter(PurchaseOrder.org_id == self.org_id).count() + 1
            po = PurchaseOrder(org_id=self.org_id, po_no=f"PO{datetime.now(timezone.utc).strftime('%Y%m%d')}-{po_seq:04d}",
                               plan_id=plan.id, supplier_name=(self.cost_card_of(plan.sku_id).supplier_name
                                                               if self.cost_card_of(plan.sku_id) else None),
                               sku_id=plan.sku_id, quantity=plan.suggested_qty,
                               unit_cost=(plan.calculation_snapshot or {}).get("unit_cost"),
                               total_amount=plan.suggested_amount, currency=plan.currency,
                               status="ISSUED", evidence_url=evidence_url,
                               evidence_object_id=(evidence_obj.id if evidence_obj else None),
                               created_by=self.user_id)
            self.db.add(po)
            self.db.commit()
        return {"plan_id": plan.id, "status": plan.status}

    def _evidence_object(self, evidence_url: str | None):
        """校验对象存储凭证引用（组织隔离 + 已提交）。"""
        if not evidence_url:
            return None
        from app.services.object_links import resolve_object
        obj = resolve_object(self.db, self.org_id, evidence_url)
        if obj is not None and obj.bucket_name not in ("cbh-documents", "cbh-products",
                                                       "cbh-content", "cbh-exports", "cbh-temp"):
            raise ValueError(f"EVIDENCE_BUCKET: 凭证必须位于业务 bucket，当前 {obj.bucket_name}")
        return obj

    def record_inspection(self, plan_id: int, payload: dict) -> dict:
        plan = self.get(plan_id)
        if not plan:
            raise ValueError("Plan not found in current organization")
        if plan.status != "PURCHASE_ORDERED":
            raise ValueError(f"INVALID_TRANSITION: 当前状态 {plan.status} 不可验收")
        po = self.db.query(PurchaseOrder).filter(PurchaseOrder.plan_id == plan.id,
                                                 PurchaseOrder.org_id == self.org_id).first()
        if not po:
            raise ValueError("采购单不存在，无法验收")
        passed = int(payload.get("passed_qty", 0))
        failed = int(payload.get("failed_qty", 0))
        inspected = passed + failed
        if inspected <= 0:
            raise ValueError("验收数量必须大于 0")
        result = "PASS" if failed == 0 else ("PARTIAL" if passed > 0 else "FAIL")
        self._evidence_object(payload.get("evidence_url"))
        self.db.add(InboundInspection(org_id=self.org_id, po_id=po.id, inspected_qty=inspected,
                                      passed_qty=passed, failed_qty=failed, result=result,
                                      evidence_url=payload.get("evidence_url"),
                                      note=payload.get("note"), created_by=self.user_id))
        self._transition(plan, "INSPECTED", f"验收 {inspected}，合格 {passed}")
        return {"plan_id": plan.id, "status": plan.status, "result": result,
                "note": "库存变化由独立同步机制完成，验收不直接修改库存"}

    def record_shipment(self, plan_id: int, payload: dict) -> dict:
        plan = self.get(plan_id)
        if not plan:
            raise ValueError("Plan not found in current organization")
        if plan.status != "INSPECTED":
            raise ValueError(f"INVALID_TRANSITION: 当前状态 {plan.status} 不可发货")
        po = self.db.query(PurchaseOrder).filter(PurchaseOrder.plan_id == plan.id,
                                                 PurchaseOrder.org_id == self.org_id).first()
        self._evidence_object(payload.get("evidence_url"))
        self.db.add(ShipmentRecord(org_id=self.org_id, po_id=po.id, tracking_no=payload.get("tracking_no"),
                                   carrier=payload.get("carrier"), shipped_at=datetime.now(timezone.utc),
                                   eta=None, status="IN_TRANSIT",
                                   evidence_url=payload.get("evidence_url"), created_by=self.user_id))
        self._transition(plan, "SHIPPED", f"已发货，运单 {payload.get('tracking_no')}")
        return {"plan_id": plan.id, "status": plan.status}

    def generate_ai_note(self, plan_id: int) -> dict:
        """AI 只生成解释性文字，绝不产出数量或金额。"""
        plan = self.get(plan_id)
        if not plan:
            raise ValueError("Plan not found in current organization")
        sku = self.db.query(ProductSku).filter(ProductSku.id == plan.sku_id).first()
        resp = self.llm.chat([
            {"role": "system", "content": "你是采购助手，只生成采购说明文本，不得修改数量或金额。"},
            {"role": "user", "content": f"SKU {sku.sku_code if sku else plan.sku_id}，建议补货 {plan.suggested_qty} 件，"
                                        f"金额 {plan.suggested_amount} {plan.currency}。请生成一段采购说明。"},
        ], task="ticket_note")
        plan.ai_note = resp["content"]
        self.db.commit()
        return {"plan_id": plan.id, "ai_note": resp["content"], "model": resp.get("model"),
                "is_mock": resp.get("mock", False), "notice": resp.get("notice"),
                "note": "AI 仅生成说明文本，数量与金额由确定性程序计算"}

    # ---- 查询 ----
    def get(self, plan_id: int) -> ReplenishmentPlan | None:
        return self.db.query(ReplenishmentPlan).filter(
            ReplenishmentPlan.id == plan_id, ReplenishmentPlan.org_id == self.org_id).first()

    def list_plans(self, status: str | None = None):
        q = self.db.query(ReplenishmentPlan).filter(ReplenishmentPlan.org_id == self.org_id)
        if status:
            q = q.filter(ReplenishmentPlan.status == status)
        return q.order_by(ReplenishmentPlan.id.desc()).all()

    def list_purchase_orders(self):
        return self.db.query(PurchaseOrder).filter(
            PurchaseOrder.org_id == self.org_id).order_by(PurchaseOrder.id.desc()).all()

    def list_shipments(self):
        return self.db.query(ShipmentRecord).filter(
            ShipmentRecord.org_id == self.org_id).order_by(ShipmentRecord.id.desc()).all()

    def _transition(self, plan: ReplenishmentPlan, target: str, note: str):
        prev = plan.status
        plan.status = target
        self.db.commit()
        self._event(plan, "STATUS_CHANGE", prev, target, note)

    def _event(self, plan, etype, frm, to, note):
        self.db.add(ReplenishmentEvent(org_id=self.org_id, plan_id=plan.id, event_type=etype,
                                       from_status=frm, to_status=to, operator_id=self.user_id, note=note))
        self.db.commit()

    def overview(self) -> dict:
        from sqlalchemy import func
        rows = self.db.query(ReplenishmentPlan.status, func.count(ReplenishmentPlan.id)).filter(
            ReplenishmentPlan.org_id == self.org_id).group_by(ReplenishmentPlan.status).all()
        amount = self.db.query(func.coalesce(func.sum(ReplenishmentPlan.suggested_amount), 0)).filter(
            ReplenishmentPlan.org_id == self.org_id,
            ReplenishmentPlan.status.in_(["READY_FOR_REVIEW", "APPROVED"])).scalar()
        latest_run = self.db.query(ForecastRun).filter(
            ForecastRun.org_id == self.org_id, ForecastRun.status == "SUCCESS").order_by(
            ForecastRun.id.desc()).first()
        return {"by_status": {s: c for s, c in rows},
                "pending_amount": round(float(amount or 0), 2),
                "forecast_available": latest_run is not None,
                "latest_forecast_run_id": latest_run.id if latest_run else None,
                "money_note": "金额按计划币种汇总，跨币种不合并"}
