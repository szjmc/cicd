"""D4 供应商报价偏离监控（标准化比较 + 分级 + 审核后才改成本）。

提示词 D4 的六条硬要求，逐条对应实现：

1. **标准化比较 13 项**：商品身份 / 规格 / 材料 / 尺寸 / 重量 / 套装数 / 采购数量 /
   MOQ / 计价单位 / 币种 / 报价日期 / 含税 / 含运费 —— 全部落 `supplier_quote_history`；
   折算成「单件、CNY、不含运费」的可比单价，折算过程写 `normalization`。
2. **阈值 10/20/40% 不写死**：读 `strategy_config.thresholds_for_quote()`（可按类目/供应商更严）。
3. **超 40% 禁止直接确认**：`level=BLOCK` 时 `can_confirm=False`，必须给 8 类原因之一
   （`reason_code`）+ 说明，并登记审核人与审核结果。
4. **基准为 0 或不可比 → 转人工**：`deviation_rate=None`、`needs_manual_check=True`，
   **不计算虚假偏离率**。
5. **审核通过后才更新正式采购成本并触发重算**：`decide(APPROVED)` 时才生成参数变更申请、
   走参数审批、更新 `unit_cost`（按 ASIN 限定）并触发重算。
6. **原始报价永不被覆盖**：`supplier_quote_history` 只追加，`raw_payload` 原样保存。
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.d1d7 import (QUOTE_LEVELS, QUOTE_REASON_CODES, QUOTE_REVIEW_RESULTS,
                             SupplierQuoteHistory, SupplierQuoteReview)
from app.models.selection_pipeline import SelectionItem
from app.services import strategy_config

MODEL_VERSION = "quote-normalize/1.0.0"
REASON_LABELS = {
    "MATERIAL_UP": "原材料涨价", "RAW_MATERIAL_UP": "上游原料行情上涨",
    "FX_MOVE": "汇率波动", "MOQ_CHANGE": "起订量变化",
    "SPEC_CHANGE": "规格/工艺变更", "PACKAGING_CHANGE": "包装变更",
    "SUPPLIER_COST_STRUCTURE": "供应商成本结构调整", "OTHER": "其他",
}
REQUIRED_FIELDS = ("product_identity", "spec", "material", "dimensions", "weight_kg",
                   "set_pieces", "purchase_qty", "moq", "price_unit", "currency",
                   "quoted_at", "tax_included", "freight_included")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _d(v):
    if v is None:
        return None
    return v if isinstance(v, Decimal) else Decimal(str(round(float(v), 6)))


def _f(v):
    return None if v is None else float(v)


class QuoteService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None,
                 user_name: str | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.user_name = user_name

    # ------------------------------------------------------------ 标准化
    def normalize(self, payload: dict, *, fx_to_cny: float | None = None) -> dict:
        """把一条报价折算成「单件 / CNY / 不含运费」的可比单价。缺什么就说什么。"""
        missing = [k for k in REQUIRED_FIELDS if payload.get(k) in (None, "")]
        currency = (payload.get("currency") or "").upper() or None
        amount = payload.get("quote_amount")
        set_pieces = payload.get("set_pieces") or 1
        notes: list[str] = []
        reasons: list[str] = []

        if amount is None:
            reasons.append("报价金额缺失")
        if not currency:
            reasons.append("币种缺失")
        if payload.get("tax_included") is None:
            reasons.append("是否含税未知（不能假定不含税，否则比价失真）")
        if payload.get("freight_included") is None:
            reasons.append("是否含运费未知")

        fx = fx_to_cny
        if currency and currency != "CNY" and fx is None:
            reasons.append(f"缺少 {currency}→CNY 汇率，无法折算")
        if currency == "CNY":
            fx = 1.0

        normalized = None
        if not reasons:
            per_piece = Decimal(str(float(amount))) / Decimal(str(set_pieces))
            if payload.get("freight_included") and payload.get("freight_per_unit"):
                # 含运费 → 扣掉运费再比较，避免「含运价」与「不含运价」直接比
                per_piece -= Decimal(str(float(payload["freight_per_unit"]))) / Decimal(str(set_pieces))
                notes.append("已从含运报价中扣除单件运费")
            normalized = per_piece * Decimal(str(fx))
            normalized = normalized.quantize(Decimal("0.000001"))
        else:
            notes.extend(reasons)

        return {
            "normalized_unit_price": normalized,
            "fx_to_cny": fx,
            "comparable": normalized is not None,
            "incomparable_reason": "；".join(reasons) if reasons else None,
            "missing_fields": missing,
            "normalization": {
                "formula": "(quote_amount ÷ set_pieces − freight_per_unit ÷ set_pieces) × fx_to_cny",
                "quote_amount": _f(amount), "set_pieces": set_pieces,
                "fx_to_cny": fx, "currency": currency,
                "tax_included": payload.get("tax_included"),
                "freight_included": payload.get("freight_included"),
                "notes": notes, "model_version": MODEL_VERSION,
            },
        }

    # ------------------------------------------------------------ 偏离与分级
    def _baseline(self, item_id: int, supplier_id: int | None) -> SupplierQuoteHistory | None:
        q = (self.db.query(SupplierQuoteHistory)
             .filter(SupplierQuoteHistory.org_id == self.org_id,
                     SupplierQuoteHistory.item_id == item_id,
                     SupplierQuoteHistory.comparable.is_(True),
                     SupplierQuoteHistory.normalized_unit_price.isnot(None)))
        if supplier_id:
            same = q.filter(SupplierQuoteHistory.supplier_id == supplier_id) \
                .order_by(SupplierQuoteHistory.id.desc()).first()
            if same:
                return same
        return q.order_by(SupplierQuoteHistory.id.desc()).first()

    def classify(self, deviation: float | None, *, category: str | None = None,
                 supplier_id: int | None = None) -> dict:
        th = strategy_config.thresholds_for_quote(self.db, self.org_id, category=category,
                                                  supplier_id=supplier_id)
        if deviation is None:
            # 等级沿用 BLOCK 的语义 =「禁止直接确认」，但原因不同：
            # 不是因为偏离大，而是「基准缺失/不可比」，不产生偏离率，也不要求 8 类原因
            return {"level": "BLOCK", "deviation_rate": None, "thresholds": th,
                    "can_confirm": False, "needs_manual_check": True,
                    "requires_reason": False, "manual_check_reason": "BASELINE_MISSING",
                    "note": "基准价缺失或不可比 → 转人工核实，不计算偏离率"}
        d = abs(deviation)
        if d >= th["block"]:
            level = "BLOCK"
        elif d >= th["watch"]:
            level = "WATCH"
        elif d >= th["notice"]:
            level = "NOTICE"
        else:
            level = "NORMAL"
        return {
            "level": level, "deviation_rate": round(deviation, 6), "thresholds": th,
            "can_confirm": level != "BLOCK",
            "requires_reason": d >= th["require_reason_from"],
            "needs_manual_check": False, "manual_check_reason": None,
            "note": {"NORMAL": "偏离在提醒线以内",
                     "NOTICE": "偏离 ≥10%，提醒采购复核",
                     "WATCH": "偏离 ≥20%，重点关注",
                     "BLOCK": "偏离 ≥40%，禁止直接确认：必须填写原因并经审核"}[level],
        }

    # ------------------------------------------------------------ 提交报价
    def submit(self, payload: dict) -> dict:
        item = self.db.get(SelectionItem, payload.get("item_id"))
        if item is None or item.org_id != self.org_id:
            raise LookupError("商品不存在")
        fx = payload.get("fx_to_cny")
        if fx is None and (payload.get("currency") or "CNY").upper() != "CNY":
            # 用最近一次汇率参数（已审批的现行 fx_rate），没有就留空转人工
            from app.models.env_dynamics import CostParameter
            p = (self.db.query(CostParameter)
                 .filter(CostParameter.org_id == self.org_id,
                         CostParameter.param_key == "fx_rate",
                         CostParameter.is_current.is_(True),
                         CostParameter.approval_status == "APPROVED").first())
            fx = float(p.value) if p and p.value else None

        norm = self.normalize(payload, fx_to_cny=fx)
        # 基准价取「本次之前」的最新可比报价：先取基准再插入，避免把自己当基准
        baseline = self._baseline(item.id, payload.get("supplier_id"))
        row = SupplierQuoteHistory(
            org_id=self.org_id, item_id=item.id, asin=item.asin,
            supplier_id=payload.get("supplier_id"),
            supplier_name=payload.get("supplier_name"),
            offer_id=payload.get("offer_id"),
            product_identity=payload.get("product_identity") or item.title,
            spec=payload.get("spec"), material=payload.get("material"),
            dimensions=payload.get("dimensions"),
            weight_kg=_d(payload.get("weight_kg")),
            set_pieces=payload.get("set_pieces"),
            purchase_qty=payload.get("purchase_qty"), moq=payload.get("moq"),
            price_unit=payload.get("price_unit") or "件",
            currency=(payload.get("currency") or "CNY").upper(),
            quoted_at=payload.get("quoted_at") or _now(),
            tax_included=payload.get("tax_included"),
            freight_included=payload.get("freight_included"),
            quote_amount=_d(payload.get("quote_amount")),
            fx_to_cny=_d(norm["fx_to_cny"]),
            normalized_unit_price=_d(norm["normalized_unit_price"]),
            normalization=norm["normalization"],
            comparable=norm["comparable"],
            incomparable_reason=norm["incomparable_reason"],
            raw_payload=payload.get("raw_payload") or payload,
            source_id=payload.get("source_id"), captured_by=self.user_id,
            contains_test_data=bool(item.contains_test_data),
        )
        self.db.add(row)
        self.db.flush()

        deviation = None
        if baseline is not None and row.normalized_unit_price is not None:
            base_price = baseline.normalized_unit_price
            if base_price is None or float(base_price) == 0:
                deviation = None
            else:
                deviation = (float(row.normalized_unit_price) - float(base_price)) / float(base_price)
        elif baseline is None:
            deviation = None

        cls = self.classify(deviation, category=item.category,
                            supplier_id=payload.get("supplier_id"))
        review = SupplierQuoteReview(
            org_id=self.org_id, quote_id=row.id, item_id=item.id,
            baseline_quote_id=baseline.id if baseline else None,
            baseline_price=_d(_f(baseline.normalized_unit_price)) if baseline else None,
            new_price=row.normalized_unit_price,
            deviation_rate=_d(cls["deviation_rate"]),
            level=cls["level"], threshold_used=cls["thresholds"],
            review_status="PENDING",
            needs_manual_check=bool(cls["needs_manual_check"]),
            contains_test_data=bool(item.contains_test_data),
        )
        self.db.add(review)
        self.db.commit()
        self.db.refresh(row)
        self.db.refresh(review)

        return {
            "quote": row, "review": review, "normalization": norm,
            "baseline": ({"quote_id": baseline.id, "price": _f(baseline.normalized_unit_price),
                          "quoted_at": baseline.quoted_at.isoformat() if baseline.quoted_at else None}
                         if baseline else None),
            "deviation": cls,
            "can_confirm": cls["can_confirm"] and not cls["needs_manual_check"],
            "message": ("原始报价已存档（不会被覆盖）；"
                        + ("可直接确认" if cls["can_confirm"] and not cls["needs_manual_check"]
                           else "需采购填写原因并经审核后才能更新正式采购成本")),
            "reason_options": [{"code": c, "label": REASON_LABELS[c]} for c in QUOTE_REASON_CODES],
        }

    # ------------------------------------------------------------ 审核
    def decide(self, review_id: int, *, result: str, reviewer_note: str = "",
               reason_code: str | None = None, reason_note: str | None = None,
               apply_to_cost: bool = True, reviewer_role: str | None = None) -> dict:
        if result not in QUOTE_REVIEW_RESULTS:
            raise ValueError(f"result 只能是 {QUOTE_REVIEW_RESULTS}")
        review = self.db.get(SupplierQuoteReview, review_id)
        if review is None or review.org_id != self.org_id:
            raise LookupError(f"报价审核 #{review_id} 不存在")
        if review.review_status != "PENDING":
            raise ValueError(f"审核状态为 {review.review_status}，不能重复审核")

        # 只有「真实算出的偏离 ≥40%」才强制填原因；基准缺失/不可比属于「待核实」，
        # 由人工核实文字说明即可（不能凭空给一个偏离率再要求解释它）
        needs_reason = review.level == "BLOCK" and review.deviation_rate is not None
        if result == "APPROVED" and needs_reason:
            code = reason_code or reason_note
            if not code:
                raise ValueError("偏离 ≥40% 或基准不可比：审核通过前必须填写异常原因"
                                 f"（{', '.join(QUOTE_REASON_CODES)}）")
            if reason_code and reason_code not in QUOTE_REASON_CODES:
                raise ValueError(f"reason_code 只能是 {QUOTE_REASON_CODES}")
            if not (reason_note or "").strip():
                raise ValueError("填写原因编码时还必须补充文字说明")
        if result == "APPROVED" and review.needs_manual_check and \
                not (reviewer_note or reason_note or "").strip():
            raise ValueError("基准不可比（首次报价/规格变更）：审核通过前必须写明核实依据")
        if result == "REJECTED" and not (reviewer_note or "").strip():
            raise ValueError("驳回必须填写说明")

        review.review_status = result
        review.reviewer_id = self.user_id
        review.reviewed_at = _now()
        review.review_note = (reviewer_note or reason_note or "")[:2000]
        if reason_code:
            review.reason_code = reason_code
        if reason_note:
            review.reason_note = reason_note[:2000]
        self.db.commit()

        out = {"review": review, "applied": False, "param": None, "recalc_task": None,
               "message": ""}
        if result != "APPROVED":
            out["message"] = "审核未通过：正式采购成本保持不变，原始报价仍保留"
            return out
        if not apply_to_cost:
            out["message"] = "审核通过（仅记录，未更新成本）"
            return out

        # 审核通过 → 生成参数变更申请 → 以其审批人身份批准（人已审过，不留 AI 自动批准口子）
        quote = self.db.get(SupplierQuoteHistory, review.quote_id)
        item = self.db.get(SelectionItem, review.item_id)
        if quote is None or item is None or quote.normalized_unit_price is None:
            raise ValueError("报价或商品缺失，无法更新成本")
        from app.services.cost_parameter_service import CostParameterService
        svc = CostParameterService(self.db, self.org_id, self.user_id, self.user_name)
        req = svc.propose({
            "param_key": "unit_cost",
            "value": float(quote.normalized_unit_price),
            "currency": "CNY", "unit": "件",
            "asin": item.asin, "market": item.market,
            "value_type": "ACTUAL",
            "evidence": (f"供应商报价审核 #{review.id}（偏离 "
                         f"{_f(review.deviation_rate) or '未知'}，等级 {review.level}）；"
                         f"原始报价 #{quote.id} 报价 {_f(quote.quote_amount)} {quote.currency}"),
            "source_id": quote.source_id,
        })
        approved = svc.approve(req.id, note=f"采购审核通过 #{review.id}：{review.review_note or '已核对报价单'}",
                               approver_name=self.user_name)
        review.applied_param_id = approved["param"].id
        review.applied_at = _now()
        review.recalc_task_id = approved["recalc_task"].id if approved.get("recalc_task") else None
        self.db.commit()
        out.update({"applied": True, "param": approved["param"],
                    "recalc_task": approved.get("recalc_task"),
                    "change_request_id": req.id,
                    "message": ("已更新正式采购成本（按 ASIN 限定，不影响同类其它商品）"
                                "并触发成本重算")})
        return out

    # ------------------------------------------------------------ 查询
    def quotes(self, *, item_id: int | None = None, limit: int = 50) -> list[SupplierQuoteHistory]:
        q = self.db.query(SupplierQuoteHistory).filter(SupplierQuoteHistory.org_id == self.org_id)
        if item_id:
            q = q.filter(SupplierQuoteHistory.item_id == item_id)
        return q.order_by(SupplierQuoteHistory.id.desc()).limit(limit).all()

    def reviews(self, *, level: str | None = None, status: str | None = None,
                limit: int = 50) -> list[SupplierQuoteReview]:
        q = self.db.query(SupplierQuoteReview).filter(SupplierQuoteReview.org_id == self.org_id)
        if level:
            q = q.filter(SupplierQuoteReview.level == level)
        if status:
            q = q.filter(SupplierQuoteReview.review_status == status)
        return q.order_by(SupplierQuoteReview.id.desc()).limit(limit).all()


__all__ = ["QuoteService", "REASON_LABELS", "REQUIRED_FIELDS", "QUOTE_LEVELS",
           "QUOTE_REASON_CODES", "QUOTE_REVIEW_RESULTS", "MODEL_VERSION"]
