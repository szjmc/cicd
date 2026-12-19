"""D6 研发一次性成本摊销 —— 服务层。

规则（对应提示词 D6）：

1. **挂载主体**：`rd_projects`（立项即可记成本，未量产也能摊销；可空关联选品条目/商品）。
2. **9 类一次性成本**：BOM、模具、打样、认证、设计、结构、测试、包装、其他
   （`RD_COST_TYPE_LABELS`；`product_rd_cost_items.cost_type` 只存枚举码）。
3. **两种摊销方式**
   - `FIRST_BATCH`：单件摊销 = 总额 ÷ 首批数量；
   - `LIFECYCLE`：每月摊销 = 总额 ÷ 摊销月数（默认取策略配置 12 个月），
     单件摊销 = 每月摊销 ÷ 预计月销。
4. **不除零、不猜**：首批数量 / 月销 / 月数 / 金额 缺失或为 0 → 该成本项状态为
   `UNKNOWN_BASE` 或 `NO_SALES`，单件摊销为 `None` 并写明缺什么，绝不按 0 计算。
5. **避免重复摊销**：`(cost_item_id, period_key, mode)` 唯一；同一期反复计算只更新同一条
   （`revision` 递增），不叠加金额；累计已摊由历史记录求和，永远 ≤ 总额。
6. **变更与终止**：销量变化只影响「本期及以后」的单件摊销，已摊金额不回溯；
   研发成本变更后按新总额重算余额；项目停售/终止后不再产生新的期次记录，
   未摊余额冻结并说明原因。
7. **8 项输出**：总额、摊销方式、摊销基数（首批量 / 月数 + 月销）、单件摊销、
   本期摊销、累计已摊、未摊余额、状态（+ 说明）。

**只写 `product_amortization_records`**；正式成本里的单件摊销由重算引擎读取本服务的
`unit_cost_for_item()`，不在本服务里改商品成本。
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from app.models.d1d7 import (ProductAmortizationRecord, ProductRdCostItem, RdProject)
from app.models.selection_pipeline import SelectionItem
from app.services import strategy_config
from app.models.env_dynamics import CostParameter  # noqa: F401  （仅供类型/导入一致性）

MODEL_VERSION = "rd-amort/1.0.0"

# 9 类一次性成本
RD_COST_TYPES = ("BOM", "MOLD", "PROTOTYPE", "CERTIFICATION", "DESIGN",
                 "STRUCTURE", "TEST", "PACKAGING", "OTHER")
RD_COST_TYPE_LABELS = {
    "BOM": "BOM 物料与样件", "MOLD": "开模/工装", "PROTOTYPE": "打样与试产",
    "CERTIFICATION": "认证与检测", "DESIGN": "外观设计", "STRUCTURE": "结构设计",
    "TEST": "可靠性/性能测试", "PACKAGING": "包装开发", "OTHER": "其他一次性投入",
}
AMORTIZATION_MODES = ("FIRST_BATCH", "LIFECYCLE")
MODE_LABELS = {"FIRST_BATCH": "按首批数量摊销", "LIFECYCLE": "按生命周期（月数×月销）摊销"}
TERMINAL_STATUS = ("TERMINATED", "CLOSED")

STATUS_LABELS = {
    "OK": "正常摊销", "NO_SALES": "缺预计月销，无法折算单件（不除零）",
    "UNKNOWN_BASE": "缺摊销基数（金额/首批量/月数），无法摊销",
    "FROZEN": "已冻结（项目终止或已摊完），不再新增摊销",
    "OVER_AMORTIZED": "已摊金额超过变更后总额，差额不再回收",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _dec(v):
    return None if v is None else round(float(v), 6)


class RdService:
    """研发项目 / 一次性成本 / 摊销计算。"""

    def __init__(self, db: Session, org_id: int, user_id: int | None = None,
                 user_name: str | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.user_name = user_name

    # ------------------------------------------------------------ 项目
    def create_project(self, payload: dict) -> RdProject:
        code = (payload.get("project_code") or "").strip()
        name = (payload.get("name") or "").strip()
        if not code or not name:
            raise ValueError("研发项目需要 project_code 与 name")
        exists = (self.db.query(RdProject)
                  .filter(RdProject.org_id == self.org_id,
                          RdProject.project_code == code).first())
        if exists:
            raise ValueError(f"项目编号 {code} 已存在（同组织内唯一）")
        status = (payload.get("status") or "ACTIVE").upper()
        if status not in ("DRAFT", "ACTIVE", "ON_HOLD", "TERMINATED", "CLOSED"):
            raise ValueError("status 只能是 DRAFT/ACTIVE/ON_HOLD/TERMINATED/CLOSED")
        item_id = payload.get("linked_item_id")
        if item_id is not None:
            item = self.db.get(SelectionItem, item_id)
            if item is None or item.org_id != self.org_id:
                raise ValueError(f"关联商品 #{item_id} 不存在")
        aim = payload.get("amortization_mode")
        if aim and aim not in AMORTIZATION_MODES:
            raise ValueError(f"默认摊销方式只能是 {AMORTIZATION_MODES}")
        proj = RdProject(
            org_id=self.org_id, project_code=code, name=name,
            business_line=payload.get("business_line") or "RND",
            product_ref=payload.get("product_ref"), linked_item_id=item_id,
            linked_product_id=payload.get("linked_product_id"),
            status=status, owner_id=payload.get("owner_id") or self.user_id,
            target_launch_at=payload.get("target_launch_at"),
            expected_monthly_sales=payload.get("expected_monthly_sales"),
            planned_first_batch_qty=payload.get("planned_first_batch_qty"),
            currency=(payload.get("currency") or "CNY").upper(),
            note=payload.get("note"), contains_test_data=True,
        )
        # 默认摊销方式写在项目 note 的元数据里（表结构复用，不新增列）
        if aim:
            proj.note = f"[default_amortization={aim}] " + (proj.note or "")
        self.db.add(proj)
        self.db.commit()
        self.db.refresh(proj)
        return proj

    def projects(self, *, status: str | None = None, limit: int = 50) -> list[RdProject]:
        q = self.db.query(RdProject).filter(RdProject.org_id == self.org_id)
        if status:
            q = q.filter(RdProject.status == status)
        return q.order_by(RdProject.id.desc()).limit(limit).all()

    def project(self, project_id: int) -> RdProject:
        proj = self.db.get(RdProject, project_id)
        if proj is None or proj.org_id != self.org_id:
            raise LookupError(f"研发项目 #{project_id} 不存在")
        return proj

    def update_project(self, project_id: int, payload: dict) -> RdProject:
        proj = self.project(project_id)
        for field in ("name", "product_ref", "target_launch_at",
                      "expected_monthly_sales", "planned_first_batch_qty", "note"):
            if field in payload:
                setattr(proj, field, payload[field])
        if "linked_item_id" in payload and payload["linked_item_id"] is not None:
            item = self.db.get(SelectionItem, payload["linked_item_id"])
            if item is None or item.org_id != self.org_id:
                raise ValueError("关联商品不存在")
            proj.linked_item_id = payload["linked_item_id"]
        if payload.get("status"):
            status = payload["status"].upper()
            if status not in ("DRAFT", "ACTIVE", "ON_HOLD", "TERMINATED", "CLOSED"):
                raise ValueError("status 非法")
            proj.status = status
        self.db.commit()
        self.db.refresh(proj)
        return proj

    def terminate(self, project_id: int, *, reason: str) -> RdProject:
        """停售/终止：不再产生新的摊销期次，未摊余额冻结（不写 0、不丢弃）。"""
        if not (reason or "").strip():
            raise ValueError("终止研发项目必须填写原因（审计要求）")
        proj = self.project(project_id)
        proj.status = "TERMINATED"
        proj.terminated_at = _now()
        proj.terminate_reason = reason[:2000]
        self.db.commit()
        self.db.refresh(proj)
        return proj

    # ------------------------------------------------------------ 成本项
    def add_cost_item(self, project_id: int, payload: dict) -> ProductRdCostItem:
        proj = self.project(project_id)
        ctype = (payload.get("cost_type") or "").upper()
        if ctype not in RD_COST_TYPES:
            raise ValueError(f"成本类型只能是 {RD_COST_TYPES}")
        amount = payload.get("amount")
        if amount is None or float(amount) <= 0:
            raise ValueError("一次性成本金额必须 > 0（金额未知时先不录，不要填 0）")
        ccy = (payload.get("currency") or proj.currency or "CNY").upper()
        mode = payload.get("amortization_mode")
        if mode and mode not in AMORTIZATION_MODES:
            raise ValueError(f"摊销方式只能是 {AMORTIZATION_MODES}")
        months = payload.get("amortization_months")
        if months is not None and int(months) <= 0:
            raise ValueError("摊销月数必须 > 0")
        qty = payload.get("first_batch_qty")
        if qty is not None and int(qty) <= 0:
            raise ValueError("首批数量必须 > 0")
        row = ProductRdCostItem(
            org_id=self.org_id, project_id=proj.id, cost_type=ctype,
            name=(payload.get("name") or RD_COST_TYPE_LABELS[ctype])[:200],
            amount=amount, currency=ccy,
            incurred_at=payload.get("incurred_at"),
            payment_status=(payload.get("payment_status") or "UNPAID").upper(),
            one_time=bool(payload.get("one_time", True)),
            amortizable=bool(payload.get("amortizable", True)),
            amortization_mode=mode, amortization_months=months,
            first_batch_qty=qty, supplier_name=payload.get("supplier_name"),
            invoice_url=payload.get("invoice_url"), note=payload.get("note"),
            contains_test_data=True,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return row

    def cost_items(self, project_id: int) -> list[ProductRdCostItem]:
        self.project(project_id)
        return (self.db.query(ProductRdCostItem)
                .filter(ProductRdCostItem.org_id == self.org_id,
                        ProductRdCostItem.project_id == project_id)
                .order_by(ProductRdCostItem.id).all())

    def void_cost_item(self, cost_item_id: int, *, reason: str) -> ProductRdCostItem:
        """作废（录错/退单）：置 VOID，不再参与摊销；已有摊销记录保留可追溯。"""
        if not (reason or "").strip():
            raise ValueError("作废成本项必须填写原因")
        row = self.db.get(ProductRdCostItem, cost_item_id)
        if row is None or row.org_id != self.org_id:
            raise LookupError(f"成本项 #{cost_item_id} 不存在")
        row.status = "VOID"
        row.note = f"[VOID] {reason}"[:2000]
        self.db.commit()
        self.db.refresh(row)
        return row

    # ------------------------------------------------------------ 摊销
    def _mode_of(self, proj: RdProject, item: ProductRdCostItem) -> str:
        if item.amortization_mode:
            return item.amortization_mode
        note = proj.note or ""
        if "[default_amortization=" in note:
            m = note.split("[default_amortization=")[1].split("]")[0].strip()
            if m in AMORTIZATION_MODES:
                return m
        return "LIFECYCLE"

    def _cumulative(self, cost_item_id: int, *, exclude_period: str | None = None,
                    mode: str | None = None) -> float:
        q = (self.db.query(ProductAmortizationRecord)
             .filter(ProductAmortizationRecord.org_id == self.org_id,
                     ProductAmortizationRecord.cost_item_id == cost_item_id))
        if mode:
            q = q.filter(ProductAmortizationRecord.mode == mode)
        total = 0.0
        for r in q.all():
            if exclude_period is not None and r.period_key == exclude_period:
                continue
            total += float(r.amortized_amount or 0)
        return round(total, 6)

    def amortize(self, project_id: int, *, period: str | None = None,
                 as_of: date | None = None) -> dict:
        """按项目计算本期摊销（幂等：同一期重复计算只更新同一条记录）。"""
        proj = self.project(project_id)
        as_of = as_of or date.today()
        default_months, months_source = strategy_config.amortization_months(self.db, self.org_id)
        items = [c for c in self.cost_items(proj.id)
                 if c.status == "ACTIVE" and c.amortizable]
        rows, skipped = [], []
        total_this_period = 0.0
        total_remaining = 0.0

        for c in items:
            mode = self._mode_of(proj, c)
            period_key = (period or (f"BATCH-1" if mode == "FIRST_BATCH"
                                     else as_of.strftime("%Y-%m"))).strip()
            if proj.status in TERMINAL_STATUS or (proj.terminated_at is not None):
                # 终止/停售：不再新增期次；已有记录保留，未摊余额冻结
                cum = self._cumulative(c.id, mode=mode)
                remaining = max(0.0, float(c.amount) - cum)
                total_remaining += remaining
                rows.append(self._frozen_row(proj, c, mode, period_key, cum, remaining))
                continue

            amount = float(c.amount)
            base_amount, base_note = self._to_project_ccy(c, proj)
            if base_amount is None:
                skipped.append({"cost_item_id": c.id, "why": base_note,
                                "status": "UNKNOWN_BASE"})
                continue

            months = c.amortization_months or default_months
            monthly_sales = proj.expected_monthly_sales
            first_batch_qty = c.first_batch_qty or proj.planned_first_batch_qty

            if mode == "FIRST_BATCH":
                if not first_batch_qty or first_batch_qty <= 0:
                    skipped.append({"cost_item_id": c.id, "status": "UNKNOWN_BASE",
                                    "why": "按首批数量摊销但缺首批数量（或为 0），不除零"})
                    continue
                per_unit = base_amount / float(first_batch_qty)
                amortized = base_amount            # 首批一次摊完
                base_desc = {"first_batch_qty": first_batch_qty, "months": None,
                             "monthly_sales": None}
            else:
                if not months or months <= 0:
                    skipped.append({"cost_item_id": c.id, "status": "UNKNOWN_BASE",
                                    "why": "缺摊销月数（或为 0），不除零"})
                    continue
                monthly = base_amount / float(months)
                if not monthly_sales or monthly_sales <= 0:
                    # 月销未知/为 0：本期摊销金额仍可算，但**单件摊销不给数**（不除零）
                    skipped.append({"cost_item_id": c.id, "status": "NO_SALES",
                                    "why": "缺预计月销（或为 0），无法折算单件摊销，不除零"})
                    rows.append(self._record(
                        proj, c, mode, period_key, base_qty=None,
                        monthly_sales=monthly_sales, months=months,
                        amortized=monthly, amount=base_amount, per_unit=None,
                        status="NO_SALES",
                        note="每月摊销金额已按总额÷月数计算；单件摊销因缺月销留空"))
                    total_this_period += monthly
                    continue
                per_unit = monthly / float(monthly_sales)
                amortized = monthly
                base_desc = {"first_batch_qty": None, "months": months,
                             "monthly_sales": monthly_sales}

            cum_before = self._cumulative(c.id, exclude_period=period_key, mode=mode)
            if cum_before >= base_amount - 1e-9:
                rows.append(self._record(
                    proj, c, mode, period_key, base_qty=base_desc.get("first_batch_qty"),
                    monthly_sales=base_desc.get("monthly_sales"), months=base_desc.get("months"),
                    amortized=0.0, amount=base_amount, per_unit=per_unit,
                    status="FROZEN", note="该项已摊销完毕，不再重复摊销"))
                total_remaining += 0.0
                continue

            amortized = min(amortized, base_amount - cum_before)   # 不超摊
            rec = self._record(
                proj, c, mode, period_key, base_qty=base_desc.get("first_batch_qty"),
                monthly_sales=base_desc.get("monthly_sales"), months=base_desc.get("months"),
                amortized=amortized, amount=base_amount, per_unit=per_unit, status="OK",
                note=("摊销月数取自策略配置默认值（%s）" % months_source
                      if mode == "LIFECYCLE" and not c.amortization_months else None))
            rows.append(rec)
            total_this_period += amortized
            total_remaining += float(rec.remaining_amount or 0)

        self.db.commit()
        return {
            "project_id": proj.id, "project_code": proj.project_code,
            "project_status": proj.status,
            "period": (period or as_of.strftime("%Y-%m")),
            "default_months": default_months, "months_source": months_source,
            "items": rows, "skipped": skipped,
            "total_one_time_cost": round(sum(float(c.amount) for c in items
                                             if c.status == "ACTIVE"), 6),
            "amortized_this_period": round(total_this_period, 6),
            "remaining_unamortized": round(total_remaining, 6),
            "model_version": MODEL_VERSION,
            "note": ("同一成本项同一期只保留一条记录（重复计算只更新 revision，不叠加金额）；"
                     "已摊金额不回溯，销量/成本变更只影响本期及以后"),
        }

    def _to_project_ccy(self, item: ProductRdCostItem, proj: RdProject):
        ccy = (item.currency or proj.currency or "CNY").upper()
        pccy = (proj.currency or "CNY").upper()
        if ccy == pccy:
            return float(item.amount), None
        # 币种不同必须有汇率，否则不猜
        fx = (self.db.query(CostParameter)
              .filter(CostParameter.org_id == self.org_id,
                      CostParameter.param_key == "fx_rate",
                      CostParameter.is_current.is_(True))
              .order_by(CostParameter.version.desc()).first())
        if fx is None or fx.value is None:
            return None, f"成本项币种 {ccy} 与项目币种 {pccy} 不同，且缺汇率参数，暂不摊销（不猜）"
        rate = float(fx.value)   # 1 USD = rate CNY 的口径
        if {ccy, pccy} == {"USD", "CNY"}:
            return (float(item.amount) * rate if ccy == "USD"
                    else float(item.amount) / rate), f"按 fx_rate v{fx.version} 折算"
        return None, f"缺少 {ccy}→{pccy} 的直接汇率，暂不摊销（不猜）"

    def _record(self, proj: RdProject, c: ProductRdCostItem, mode: str, period_key: str, *,
                base_qty, monthly_sales, months, amortized: float, amount: float,
                per_unit: float | None, status: str, note: str | None,
                exclude_self: bool = True) -> ProductAmortizationRecord:
        """写/更新一条期次记录（唯一键命中即更新，revision+1，不叠加金额）。

        `exclude_self=True` 表示重新计算「本期」时先把本期旧值排除再累计；
        冻结行（amortized=0）要保留本期的既有摊销额，故传 False。
        """
        row = (self.db.query(ProductAmortizationRecord)
               .filter(ProductAmortizationRecord.org_id == self.org_id,
                       ProductAmortizationRecord.cost_item_id == c.id,
                       ProductAmortizationRecord.period_key == period_key,
                       ProductAmortizationRecord.mode == mode).first())
        cum_before = self._cumulative(c.id,
                                      exclude_period=(period_key if exclude_self else None),
                                      mode=mode)
        cumulative = round(cum_before + float(amortized or 0), 6)
        remaining = round(float(amount) - cumulative, 6)
        if remaining < -1e-9:
            status = "OVER_AMORTIZED"
            note = ((note or "") + "；已摊金额超过变更后总额，差额不再回收").strip("；")
            remaining = 0.0
        if row is None:
            row = ProductAmortizationRecord(
                org_id=self.org_id, project_id=proj.id, cost_item_id=c.id,
                item_id=proj.linked_item_id, mode=mode, period_key=period_key,
                base_qty=base_qty, monthly_sales_used=monthly_sales, months_used=months,
                amortized_amount=_dec(amortized), cumulative_amount=cumulative,
                remaining_amount=remaining, currency=proj.currency or "CNY",
                unit_amortized_cost=_dec(per_unit), revision=1, status=status,
                note=note, computed_at=_now(), model_version=MODEL_VERSION,
            )
            self.db.add(row)
            self.db.flush()
        else:
            row.base_qty = base_qty
            row.monthly_sales_used = monthly_sales
            row.months_used = months
            row.amortized_amount = _dec(amortized)
            row.cumulative_amount = cumulative
            row.remaining_amount = remaining
            row.unit_amortized_cost = _dec(per_unit)
            row.revision = (row.revision or 1) + 1
            row.status = status
            row.note = note
            row.computed_at = _now()
            row.model_version = MODEL_VERSION
            self.db.flush()
        return row

    def _frozen_row(self, proj: RdProject, c: ProductRdCostItem, mode: str,
                    period_key: str, cum: float, remaining: float) -> ProductAmortizationRecord:
        # 已有本期记录时**不覆盖**：覆盖会把原先真实摊销额改成 0，等于销毁历史
        existing = (self.db.query(ProductAmortizationRecord)
                    .filter(ProductAmortizationRecord.org_id == self.org_id,
                            ProductAmortizationRecord.cost_item_id == c.id,
                            ProductAmortizationRecord.period_key == period_key,
                            ProductAmortizationRecord.mode == mode).first())
        if existing is not None:
            if existing.status != "FROZEN":
                existing.status = "FROZEN"
                existing.note = ((existing.note or "") +
                                 "；项目已终止/停售，本期后不再摊销").strip("；")
            return existing
        return self._record(
            proj, c, mode, period_key, base_qty=None, monthly_sales=None, months=None,
            amortized=0.0, amount=cum + remaining, per_unit=None, status="FROZEN",
            note=("项目已终止/停售：不再新增摊销，未摊余额冻结"
                  f"（剩余 {remaining:.2f} {proj.currency}）"),
            exclude_self=False)

    # ------------------------------------------------------------ 查询与对外口径
    def records(self, *, project_id: int | None = None, cost_item_id: int | None = None,
                limit: int = 100) -> list[ProductAmortizationRecord]:
        q = self.db.query(ProductAmortizationRecord).filter(
            ProductAmortizationRecord.org_id == self.org_id)
        if project_id:
            q = q.filter(ProductAmortizationRecord.project_id == project_id)
        if cost_item_id:
            q = q.filter(ProductAmortizationRecord.cost_item_id == cost_item_id)
        return q.order_by(ProductAmortizationRecord.id.desc()).limit(limit).all()

    def summary(self, project_id: int) -> dict:
        """项目摊销汇总（8 项输出 + 逐成本项明细）。"""
        proj = self.project(project_id)
        items = self.cost_items(proj.id)
        recs = self.records(project_id=proj.id, limit=500)
        latest: dict[int, ProductAmortizationRecord] = {}
        for r in recs:
            latest.setdefault(r.cost_item_id, r)
        by_item = []
        total_amount = 0.0
        for c in items:
            if c.status != "ACTIVE" or not c.amortizable:
                continue
            total_amount += float(c.amount)
            rec = latest.get(c.id)
            by_item.append({
                "cost_item_id": c.id, "cost_type": c.cost_type,
                "cost_type_label": RD_COST_TYPE_LABELS.get(c.cost_type, c.cost_type),
                "name": c.name, "amount": float(c.amount), "currency": c.currency,
                "mode": self._mode_of(proj, c),
                "mode_label": MODE_LABELS[self._mode_of(proj, c)],
                "months": rec.months_used if rec else (c.amortization_months),
                "monthly_sales": rec.monthly_sales_used if rec else proj.expected_monthly_sales,
                "unit_amortized_cost": _dec(rec.unit_amortized_cost) if rec else None,
                "amortized_this_period": _dec(rec.amortized_amount) if rec else None,
                "cumulative_amount": _dec(rec.cumulative_amount) if rec else 0.0,
                "remaining_amount": (_dec(rec.remaining_amount) if rec else float(c.amount)),
                "status": rec.status if rec else "NOT_CALCULATED",
                "status_label": STATUS_LABELS.get(rec.status if rec else "NOT_CALCULATED",
                                                 "尚未计算"),
                "note": rec.note if rec else None,
            })
        unit_total = sum((b["unit_amortized_cost"] or 0.0) for b in by_item)
        unknown = [b["cost_item_id"] for b in by_item
                   if b["unit_amortized_cost"] is None]
        return {
            "project_id": proj.id, "project_code": proj.project_code, "name": proj.name,
            "status": proj.status, "currency": proj.currency,
            "linked_item_id": proj.linked_item_id,
            "expected_monthly_sales": proj.expected_monthly_sales,
            "planned_first_batch_qty": proj.planned_first_batch_qty,
            "total_one_time_cost": round(total_amount, 6),
            "unit_amortized_total": _dec(unit_total) if not unknown else None,
            "items_missing_unit_cost": unknown,
            "items": by_item,
            "note": ("单件摊销合计在缺基数/缺月销时为 null（不按 0 汇总），"
                     "缺项见 items_missing_unit_cost"),
        }

    def unit_cost_for_item(self, item_id: int) -> dict:
        """某商品当前应摊入单件的研发成本（供重算引擎/前端读取，CNY/件）。"""
        proj = (self.db.query(RdProject)
                .filter(RdProject.org_id == self.org_id,
                        RdProject.linked_item_id == item_id,
                        RdProject.status.notin_(("CLOSED",))).first())
        if proj is None:
            return {"item_id": item_id, "project_id": None, "unit_cost_cny": None,
                    "status": "NO_PROJECT", "note": "该商品未关联研发项目"}
        s = self.summary(proj.id)
        return {"item_id": item_id, "project_id": proj.id,
                "project_code": proj.project_code, "currency": proj.currency,
                "unit_cost_cny": s["unit_amortized_total"],
                "unit_cost_by_item": {b["cost_item_id"]: b["unit_amortized_cost"]
                                      for b in s["items"]},
                "missing": s["items_missing_unit_cost"],
                "status": ("OK" if s["unit_amortized_total"] is not None
                           else "INCOMPLETE"),
                "note": ("合成单件摊销；为 null 表示有成本项缺月销/基数，不按 0 处理"
                         if s["unit_amortized_total"] is None else "已按最新摊销记录汇总"),
                "model_version": MODEL_VERSION}


def project_dict(p: RdProject) -> dict:
    return {
        "id": p.id, "project_code": p.project_code, "name": p.name,
        "business_line": p.business_line, "product_ref": p.product_ref,
        "linked_item_id": p.linked_item_id, "linked_product_id": p.linked_product_id,
        "status": p.status, "owner_id": p.owner_id,
        "target_launch_at": p.target_launch_at.isoformat() if p.target_launch_at else None,
        "expected_monthly_sales": p.expected_monthly_sales,
        "planned_first_batch_qty": p.planned_first_batch_qty,
        "currency": p.currency,
        "terminated_at": p.terminated_at.isoformat() if p.terminated_at else None,
        "terminate_reason": p.terminate_reason, "note": p.note,
        "contains_test_data": p.contains_test_data,
    }


def cost_item_dict(c: ProductRdCostItem) -> dict:
    return {
        "id": c.id, "project_id": c.project_id, "cost_type": c.cost_type,
        "cost_type_label": RD_COST_TYPE_LABELS.get(c.cost_type, c.cost_type),
        "name": c.name, "amount": float(c.amount) if c.amount is not None else None,
        "currency": c.currency,
        "incurred_at": c.incurred_at.isoformat() if c.incurred_at else None,
        "payment_status": c.payment_status, "one_time": c.one_time,
        "amortizable": c.amortizable, "amortization_mode": c.amortization_mode,
        "amortization_months": c.amortization_months,
        "first_batch_qty": c.first_batch_qty, "supplier_name": c.supplier_name,
        "status": c.status, "note": c.note, "contains_test_data": c.contains_test_data,
    }


def record_dict(r: ProductAmortizationRecord) -> dict:
    return {
        "id": r.id, "project_id": r.project_id, "cost_item_id": r.cost_item_id,
        "item_id": r.item_id, "mode": r.mode, "period_key": r.period_key,
        "base_qty": float(r.base_qty) if r.base_qty is not None else None,
        "monthly_sales_used": (float(r.monthly_sales_used)
                               if r.monthly_sales_used is not None else None),
        "months_used": r.months_used,
        "amortized_amount": float(r.amortized_amount) if r.amortized_amount is not None else None,
        "cumulative_amount": (float(r.cumulative_amount)
                              if r.cumulative_amount is not None else None),
        "remaining_amount": float(r.remaining_amount) if r.remaining_amount is not None else None,
        "unit_amortized_cost": (float(r.unit_amortized_cost)
                                if r.unit_amortized_cost is not None else None),
        "currency": r.currency, "revision": r.revision, "status": r.status,
        "status_label": STATUS_LABELS.get(r.status, r.status),
        "note": r.note,
        "computed_at": r.computed_at.isoformat() if r.computed_at else None,
        "model_version": r.model_version,
    }


__all__ = ["RdService", "RD_COST_TYPES", "RD_COST_TYPE_LABELS", "AMORTIZATION_MODES",
           "MODE_LABELS", "STATUS_LABELS", "project_dict", "cost_item_dict",
           "record_dict", "MODEL_VERSION"]
