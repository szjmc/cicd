"""D2 关税动态调整与真实成本计算。

红线（提示词 D2）：

- **禁止**用 `(1+新税率)/(1+旧税率)` 估算关税 —— 必须独立算
  `duty_amount = 计税基础 × 适用税率`；
- 支持 HS / 原产国 / 出口国 / 目的国 / 目的地区域 / 申报价值 / 计税基础 /
  基础税率 / 附加税 / 反倾销 / 反补贴 / 豁免 / 免税额 / 生效失效 / 来源 / 政策版本；
- 多税种按**法规计税顺序**与各自的**计税基础**累进，不得无条件相加；
- `landed_cost = 采购 + 国际运费 + 关税 + 清关费 + 其他`；
- **HS 缺失不得套用猜测税率**：直接置 `HS_MISSING` 转人工核实，duty 留空（不填 0）；
- 每次计算保存完整字段（命中规则 id/版本/税率/计税基础、模型版本、计算状态）。

计税顺序（数值小的先算）：

```
100 BASE（基础关税）        基础：申报货值 / CIF / 从量
200 ADDITIONAL（301/232 等） 基础：通常仍是申报货值；可配置为「已含前面税」
300 ANTIDUMPING（反倾销）    基础：多为 CIF 或 已含关税
400 COUNTERVAILING（反补贴）
500 EXCISE（消费税）
600 VAT（进口增值税，通常以「CIF + 关税」为基数）
```

规则匹配：HS 支持前缀（`8504` 命中 `8504.40.90`），命中多条时按
「HS 位数多 → 原产国明确 → 目的国明确 → 区域明确」排序取最具体；
同具体度且税率不同 → 整笔计算置 `RULE_CONFLICT` 交人工，不「取第一条」蒙过去。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models.d1d7 import (CALC_STATUS, DUTY_BASES, DUTY_RULE_STATUS, DUTY_TYPES,
                             DutyCalculation, DutyRule, ProductCustomsProfile)
from app.models.selection_pipeline import SelectionItem

MODEL_VERSION = "duty-calc/1.0.0"

#: 计税顺序与默认计税基础（可被规则行覆盖）
DUTY_ORDER = {"BASE": 100, "ADDITIONAL": 200, "ANTIDUMPING": 300,
              "COUNTERVAILING": 400, "EXCISE": 500, "VAT": 600}
DEFAULT_BASIS = {"BASE": "CUSTOMS_VALUE", "ADDITIONAL": "CUSTOMS_VALUE",
                 "ANTIDUMPING": "CUSTOMS_VALUE_PLUS_FREIGHT",
                 "COUNTERVAILING": "CUSTOMS_VALUE_PLUS_FREIGHT",
                 "EXCISE": "CUSTOMS_VALUE_PLUS_DUTY", "VAT": "CUSTOMS_VALUE_PLUS_DUTY"}
#: 不进入 landed_cost 的税种（增值税/消费税通常可抵扣或另计，单独列示）
EXCLUDED_FROM_LANDED = {"VAT"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _d(value) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    return Decimal(str(round(float(value), 6)))


def _f(value) -> float | None:
    return None if value is None else float(value)


class DutyService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None,
                 user_name: str | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.user_name = user_name

    # ------------------------------------------------------------ 规则 CRUD
    def list_rules(self, *, status: str | None = "ACTIVE", hs_code: str | None = None,
                   dest_country: str | None = None) -> list[DutyRule]:
        q = self.db.query(DutyRule).filter(DutyRule.org_id == self.org_id)
        if status:
            q = q.filter(DutyRule.status == status)
        if hs_code:
            q = q.filter(DutyRule.hs_code.like(f"{hs_code.replace('.', '')[:4]}%"))
        if dest_country:
            q = q.filter(DutyRule.dest_country == dest_country)
        return q.order_by(DutyRule.dest_country, DutyRule.hs_code, DutyRule.calc_order).all()

    def create_rule(self, payload: dict) -> DutyRule:
        """新增规则：先 DRAFT，审批后才 ACTIVE（未批不参与计算）。"""
        duty_type = payload.get("duty_type") or "BASE"
        if duty_type not in DUTY_TYPES:
            raise ValueError(f"duty_type 只能是 {DUTY_TYPES}")
        if not (payload.get("dest_country") or "").strip():
            raise ValueError("目的国必填")
        if payload.get("rate") is None and payload.get("amount_per_unit") is None \
                and not payload.get("is_exempt"):
            raise ValueError("税率、从量税额、豁免至少给一个")
        if payload.get("rate") is not None and not (0 <= float(payload["rate"]) <= 3):
            raise ValueError("税率应在 [0, 3] 区间（3 = 300%）")
        basis = payload.get("basis") or DEFAULT_BASIS[duty_type]
        if basis not in DUTY_BASES:
            raise ValueError(f"basis 只能是 {DUTY_BASES}")
        rule = DutyRule(
            org_id=self.org_id,
            hs_code=(payload.get("hs_code") or None),
            origin_country=payload.get("origin_country"),
            dest_country=payload["dest_country"].strip().upper(),
            dest_region=payload.get("dest_region"),
            duty_type=duty_type, rate=_d(payload.get("rate")),
            amount_per_unit=_d(payload.get("amount_per_unit")),
            currency=payload.get("currency") or "CNY",
            basis=basis,
            exemption_amount=_d(payload.get("exemption_amount")),
            exemption_currency=payload.get("exemption_currency"),
            is_exempt=bool(payload.get("is_exempt")),
            calc_order=int(payload.get("calc_order") or DUTY_ORDER[duty_type]),
            conditions=payload.get("conditions"),
            policy_title=payload.get("policy_title"),
            policy_url=payload.get("policy_url"),
            source_id=payload.get("source_id"), event_id=payload.get("event_id"),
            effective_from=payload.get("effective_from"),
            effective_to=payload.get("effective_to"),
            version=1, status="DRAFT",
            contains_test_data=True, data_source=payload.get("data_source") or "TEST",
            created_by=self.user_id,
        )
        self.db.add(rule)
        self.db.commit()
        self.db.refresh(rule)
        return rule

    def approve_rule(self, rule_id: int, *, note: str = "") -> DutyRule:
        rule = self._get_rule(rule_id)
        if rule.status != "DRAFT":
            raise ValueError(f"规则状态为 {rule.status}，只有 DRAFT 可审批")
        # 同 (hs, origin, dest, type) 的旧 ACTIVE 规则置 EXPIRED 并记录 superseded_by
        olds = (self.db.query(DutyRule)
                .filter(DutyRule.org_id == self.org_id, DutyRule.status == "ACTIVE",
                        DutyRule.hs_code == rule.hs_code,
                        DutyRule.origin_country == rule.origin_country,
                        DutyRule.dest_country == rule.dest_country,
                        DutyRule.duty_type == rule.duty_type).all())
        rule.status = "ACTIVE"
        rule.approved_by = self.user_id
        rule.approved_at = _now()
        today = date.today()
        for old in olds:
            old.superseded_by = rule.id
            rule.version = max(rule.version, (old.version or 1) + 1)
            new_from = rule.effective_from
            if new_from is None or new_from <= today:
                # 立即生效：旧规则整条失效
                old.status = "EXPIRED"
                if new_from and (old.effective_to is None or old.effective_to > new_from):
                    old.effective_to = new_from
            else:
                # 未来才生效：旧规则保留到新规则生效前一天，保证历史重算仍取旧税率
                cutoff = new_from - timedelta(days=1)
                if old.effective_to is None or old.effective_to > cutoff:
                    old.effective_to = cutoff
        self.db.commit()
        self.db.refresh(rule)
        return rule

    def revoke_rule(self, rule_id: int, *, note: str) -> DutyRule:
        rule = self._get_rule(rule_id)
        if rule.status != "ACTIVE":
            raise ValueError(f"规则状态为 {rule.status}，只有 ACTIVE 可撤销")
        if not (note or "").strip():
            raise ValueError("撤销必须填写原因")
        rule.status = "REVOKED"
        self.db.commit()
        return rule

    def _get_rule(self, rule_id: int) -> DutyRule:
        rule = self.db.get(DutyRule, rule_id)
        if rule is None or rule.org_id != self.org_id:
            raise LookupError(f"关税规则 #{rule_id} 不存在")
        return rule

    # ------------------------------------------------------------ 报关档案
    def upsert_customs_profile(self, payload: dict) -> ProductCustomsProfile:
        item_id = payload.get("item_id")
        dest = (payload.get("dest_country") or "").strip().upper()
        if not dest:
            raise ValueError("目的国必填")
        row = (self.db.query(ProductCustomsProfile)
               .filter(ProductCustomsProfile.org_id == self.org_id,
                       ProductCustomsProfile.item_id == item_id,
                       ProductCustomsProfile.dest_country == dest).first())
        if row is None:
            row = ProductCustomsProfile(org_id=self.org_id, item_id=item_id,
                                        dest_country=dest, currency=payload.get("currency") or "CNY")
            self.db.add(row)
        for k in ("asin", "hs_code", "hs_source", "origin_country", "incoterm", "note"):
            if payload.get(k) is not None:
                setattr(row, k, payload[k])
        if payload.get("declared_value") is not None:
            row.declared_value = _d(payload["declared_value"])
        if payload.get("weight_kg") is not None:
            row.weight_kg = _d(payload["weight_kg"])
        if payload.get("hs_confirmed") is not None:
            row.hs_confirmed = bool(payload["hs_confirmed"])
        else:
            row.hs_confirmed = bool(row.hs_code and payload.get("hs_source"))
        self.db.commit()
        self.db.refresh(row)
        return row

    def get_customs_profile(self, item_id: int, dest_country: str) -> ProductCustomsProfile | None:
        return (self.db.query(ProductCustomsProfile)
                .filter(ProductCustomsProfile.org_id == self.org_id,
                        ProductCustomsProfile.item_id == item_id,
                        ProductCustomsProfile.dest_country == dest_country.upper()).first())

    # ------------------------------------------------------------ 规则匹配
    @staticmethod
    def _specificity(rule: DutyRule, hs: str | None, origin: str | None,
                     dest: str | None, region: str | None) -> tuple:
        hs_digits = (rule.hs_code or "").replace(".", "")
        match_len = 0
        if hs_digits and hs:
            h = hs.replace(".", "")
            if h.startswith(hs_digits):
                match_len = len(hs_digits)
        return (match_len,
                1 if rule.origin_country else 0,
                1 if (rule.dest_country and dest and rule.dest_country == dest) else 0,
                1 if (rule.dest_region and region and rule.dest_region == region) else 0,
                -int(rule.calc_order or DUTY_ORDER.get(rule.duty_type, 100)))

    def match_rules(self, *, hs_code: str | None, origin_country: str | None,
                    dest_country: str, dest_region: str | None = None,
                    as_of: date | None = None) -> dict:
        """返回 {rules, conflicts, ignored_draft} —— 只看 ACTIVE 且生效期覆盖 as_of 的规则。"""
        as_of = as_of or date.today()
        dest = (dest_country or "").strip().upper()
        rules = (self.db.query(DutyRule)
                 .filter(DutyRule.org_id == self.org_id, DutyRule.status == "ACTIVE",
                         DutyRule.dest_country == dest).all())
        picked: dict[str, list[tuple[tuple, DutyRule]]] = {}
        for r in rules:
            if r.effective_from and r.effective_from > as_of:
                continue
            if r.effective_to and r.effective_to < as_of:
                continue
            if r.origin_country and origin_country and r.origin_country.upper() != origin_country.upper():
                continue
            if r.dest_region and dest_region and r.dest_region != dest_region:
                continue
            digits = (r.hs_code or "").replace(".", "")
            if digits:
                if not hs_code:
                    continue                      # 需要 HS 才能匹配，没有就不套
                if not hs_code.replace(".", "").startswith(digits):
                    continue
            spec = self._specificity(r, hs_code, origin_country, dest, dest_region)
            picked.setdefault(r.duty_type, []).append((spec, r))

        chosen: list[DutyRule] = []
        conflicts: list[dict] = []
        for dtype, items in picked.items():
            items.sort(key=lambda x: x[0], reverse=True)
            best_spec = items[0][0]
            same = [r for spec, r in items if spec[:4] == best_spec[:4]]
            rates = {(_f(r.rate), r.is_exempt) for r in same}
            if len(rates) > 1:
                conflicts.append({
                    "duty_type": dtype,
                    "rule_ids": [r.id for r in same],
                    "rates": [{"rule_id": r.id, "rate": _f(r.rate), "exempt": r.is_exempt}
                              for r in same],
                    "why": "同一具体度下多条规则税率不同，需关务确认适用哪条（不做「取第一条」）",
                })
                continue
            chosen.append(items[0][1])
        chosen.sort(key=lambda r: (r.calc_order or DUTY_ORDER.get(r.duty_type, 100), r.id))
        return {"rules": chosen, "conflicts": conflicts,
                "as_of": as_of.isoformat(), "matched_count": len(chosen)}

    # ------------------------------------------------------------ 计算
    def calculate(self, *, item_id: int | None = None, hs_code: str | None = None,
                  origin_country: str | None = None, dest_country: str | None = None,
                  dest_region: str | None = None, declared_value: float | None = None,
                  currency: str = "CNY", purchase_cost: float | None = None,
                  freight: float | None = None, clearance_fee: float | None = None,
                  other_cost: float | None = None, quantity: float | None = None,
                  weight_kg: float | None = None, as_of: date | None = None,
                  mode: str = "ACTUAL", persist: bool = True) -> dict:
        """计算一笔关税并留痕。

        `mode=FORECAST` 用于情景试算：同样计算，但落库时与 ACTUAL 分开（不覆盖正式成本）。
        """
        item = None
        if item_id is not None:
            item = self.db.get(SelectionItem, item_id)
            if item is None or item.org_id != self.org_id:
                raise LookupError(f"商品 #{item_id} 不存在")
            dest_country = dest_country or getattr(item, "market", None)
            # 报关档案补全缺失信息
            if dest_country:
                prof = self.get_customs_profile(item_id, dest_country)
                if prof:
                    hs_code = hs_code or prof.hs_code
                    origin_country = origin_country or prof.origin_country
                    if declared_value is None and prof.declared_value is not None:
                        declared_value = _f(prof.declared_value)
                    if weight_kg is None and prof.weight_kg is not None:
                        weight_kg = _f(prof.weight_kg)
                    currency = prof.currency or currency

        if not dest_country:
            raise ValueError("目的国必填")
        dest_country = dest_country.upper()

        base_currency = currency or "CNY"
        declared = float(declared_value) if declared_value is not None else None

        # HS 缺失：不套任何税率，直接转人工核实
        if not (hs_code or "").strip():
            result = {
                "status": "HS_MISSING",
                "status_note": "缺少 HS 编码，未套用任何税率（不得猜测），需关务补全后重算",
                "hs_code": None, "dest_country": dest_country, "origin_country": origin_country,
                "declared_value": declared, "declared_currency": base_currency,
                "duty_amount": None, "other_tax_amount": None, "total_tax": None,
                "landed_cost": None, "landed_currency": base_currency,
                "breakdown": [], "rule_ids": [], "rule_versions": [],
                "rule_version": None, "model_version": MODEL_VERSION,
                "mode": mode, "as_of": (as_of or date.today()).isoformat(),
                "conflicts": [],
            }
            return self._persist(result, item, item_id, persist)

        matched = self.match_rules(hs_code=hs_code, origin_country=origin_country,
                                   dest_country=dest_country, dest_region=dest_region,
                                   as_of=as_of)
        rules: list[DutyRule] = matched["rules"]
        if matched["conflicts"]:
            result = {
                "status": "RULE_CONFLICT",
                "status_note": "同一具体度命中多条不同税率规则，需关务确认",
                "hs_code": hs_code, "dest_country": dest_country,
                "origin_country": origin_country,
                "declared_value": declared, "declared_currency": base_currency,
                "duty_amount": None, "other_tax_amount": None, "total_tax": None,
                "landed_cost": None, "landed_currency": base_currency,
                "breakdown": [], "rule_ids": [], "rule_versions": [],
                "rule_version": None, "model_version": MODEL_VERSION, "mode": mode,
                "as_of": matched["as_of"], "conflicts": matched["conflicts"],
            }
            return self._persist(result, item, item_id, persist)

        if declared is None:
            result = {
                "status": "RATE_MISSING",
                "status_note": "缺少申报货值，无法计算计税基础（不按 0 处理）",
                "hs_code": hs_code, "dest_country": dest_country,
                "origin_country": origin_country, "declared_value": None,
                "declared_currency": base_currency, "duty_amount": None,
                "other_tax_amount": None, "total_tax": None, "landed_cost": None,
                "landed_currency": base_currency, "breakdown": [], "rule_ids": [],
                "rule_versions": [], "rule_version": None, "model_version": MODEL_VERSION,
                "mode": mode, "as_of": matched["as_of"], "conflicts": [],
            }
            return self._persist(result, item, item_id, persist)

        if not rules:
            # 没有命中任何规则 ≠ 免税：可能是规则库缺这条 HS
            result = {
                "status": "MANUAL_REVIEW",
                "status_note": f"HS {hs_code} 在 {dest_country} 下没有命中任何生效规则，"
                               f"按「规则缺失」转人工核实，不默认 0 税率",
                "hs_code": hs_code, "dest_country": dest_country,
                "origin_country": origin_country, "declared_value": declared,
                "declared_currency": base_currency, "duty_amount": None,
                "other_tax_amount": None, "total_tax": None,
                "landed_cost": (declared + (freight or 0) + (clearance_fee or 0) + (other_cost or 0))
                if purchase_cost is None else None,
                "landed_currency": base_currency, "breakdown": [], "rule_ids": [],
                "rule_versions": [], "rule_version": None, "model_version": MODEL_VERSION,
                "mode": mode, "as_of": matched["as_of"], "conflicts": [],
            }
            return self._persist(result, item, item_id, persist)

        # —— 按计税顺序累进 ——
        duty_total = Decimal("0")
        other_total = Decimal("0")
        breakdown: list[dict] = []
        running_duty = Decimal("0")     # 已算的关税类合计（供 CUSTOMS_VALUE_PLUS_DUTY 用）
        freight_d = _d(freight or 0)
        for rule in rules:
            rate = rule.rate
            dtype = rule.duty_type
            basis_kind = rule.basis or DEFAULT_BASIS.get(dtype, "CUSTOMS_VALUE")
            # 免税额判定（按申报货值）
            if (not rule.is_exempt and rule.exemption_amount is not None
                    and declared <= float(rule.exemption_amount)):
                breakdown.append({
                    "rule_id": rule.id, "duty_type": dtype, "basis": basis_kind,
                    "base_amount": _f(_d(declared)), "rate": _f(rate),
                    "amount": 0.0,
                    "note": f"申报货值 {declared:.2f} ≤ 免税额 "
                            f"{_f(rule.exemption_amount):.2f}，免征",
                    "exempted": True,
                })
                continue
            if rule.is_exempt:
                breakdown.append({
                    "rule_id": rule.id, "duty_type": dtype, "basis": basis_kind,
                    "base_amount": _f(_d(declared)), "rate": None, "amount": 0.0,
                    "note": "规则声明豁免", "exempted": True,
                })
                continue

            if basis_kind == "CUSTOMS_VALUE":
                base = _d(declared)
            elif basis_kind == "CUSTOMS_VALUE_PLUS_FREIGHT":
                base = _d(declared) + freight_d
            elif basis_kind == "CUSTOMS_VALUE_PLUS_DUTY":
                base = _d(declared) + running_duty
            elif basis_kind == "QUANTITY":
                if not quantity:
                    breakdown.append({
                        "rule_id": rule.id, "duty_type": dtype, "basis": basis_kind,
                        "base_amount": None, "rate": _f(rate), "amount": None,
                        "note": "从量税需要数量，未提供 → 该项留空待补", "exempted": False,
                    })
                    continue
                base = _d(quantity)
            elif basis_kind == "WEIGHT":
                if not weight_kg:
                    breakdown.append({
                        "rule_id": rule.id, "duty_type": dtype, "basis": basis_kind,
                        "base_amount": None, "rate": _f(rate), "amount": None,
                        "note": "从量税需要重量，未提供 → 该项留空待补", "exempted": False,
                    })
                    continue
                base = _d(weight_kg)
            else:
                base = _d(declared)

            if basis_kind in ("QUANTITY", "WEIGHT"):
                amount = (_d(rule.amount_per_unit) or Decimal("0")) * base
                eff_rate = None
            else:
                if rate is None:
                    breakdown.append({
                        "rule_id": rule.id, "duty_type": dtype, "basis": basis_kind,
                        "base_amount": _f(base), "rate": None, "amount": None,
                        "note": "规则没有税率（既非从量也非豁免）→ 转人工", "exempted": False,
                    })
                    continue
                eff_rate = rate
                amount = base * rate

            if dtype in EXCLUDED_FROM_LANDED:
                other_total += amount
            else:
                duty_total += amount
                running_duty += amount
            breakdown.append({
                "rule_id": rule.id, "duty_type": dtype, "basis": basis_kind,
                "base_amount": _f(base), "rate": _f(eff_rate) if eff_rate is not None else None,
                "amount": _f(amount), "note": None, "exempted": False,
                "policy_title": rule.policy_title, "rule_version": rule.version,
                "rule_clause": self._rule_clause(rule),
            })

        landed = None
        if purchase_cost is not None:
            landed = (_d(purchase_cost) + freight_d + duty_total
                      + _d(clearance_fee or 0) + _d(other_cost or 0))
        total_tax = duty_total + other_total
        rule_version = "|".join(f"{r.id}@v{r.version}" for r in rules)
        result = {
            "status": "OK" if breakdown else "MANUAL_REVIEW",
            "status_note": None if breakdown else "命中规则但没有可计算的项，转人工",
            "hs_code": hs_code, "dest_country": dest_country,
            "origin_country": origin_country,
            "declared_value": declared, "declared_currency": base_currency,
            "duty_amount": _f(duty_total), "other_tax_amount": _f(other_total),
            "total_tax": _f(total_tax),
            "landed_cost": _f(landed), "landed_currency": base_currency,
            "purchase_cost": purchase_cost, "freight": _f(freight_d),
            "clearance_fee": clearance_fee, "other_cost": other_cost,
            "breakdown": breakdown,
            "rule_ids": [r.id for r in rules],
            "rule_versions": [{"rule_id": r.id, "version": r.version,
                               "duty_type": r.duty_type, "rate": _f(r.rate),
                               "basis": r.basis} for r in rules],
            "rule_version": rule_version, "model_version": MODEL_VERSION,
            "mode": mode, "as_of": matched["as_of"], "conflicts": [],
        }
        return self._persist(result, item, item_id, persist)

    @staticmethod
    def _rule_clause(rule: DutyRule) -> str:
        parts = []
        if rule.hs_code:
            parts.append(f"HS {rule.hs_code}")
        if rule.origin_country:
            parts.append(f"原产国 {rule.origin_country}")
        parts.append(f"目的国 {rule.dest_country}")
        if rule.dest_region:
            parts.append(rule.dest_region)
        if rule.effective_from or rule.effective_to:
            parts.append(f"有效期 {rule.effective_from or '-'}~{rule.effective_to or '-'}")
        return "，".join(parts)

    def _persist(self, result: dict, item, item_id: int | None, persist: bool) -> dict:
        if not persist:
            return result
        row = DutyCalculation(
            org_id=self.org_id, item_id=item_id,
            asin=getattr(item, "asin", None) if item else result.get("asin"),
            hs_code=result["hs_code"], origin_country=result["origin_country"],
            dest_country=result["dest_country"],
            declared_value=_d(result["declared_value"]),
            declared_currency=result["declared_currency"],
            duty_amount=_d(result["duty_amount"]),
            other_tax_amount=_d(result["other_tax_amount"]),
            total_tax=_d(result["total_tax"]),
            landed_cost=_d(result["landed_cost"]),
            landed_currency=result["landed_currency"],
            rule_ids=result["rule_ids"], rule_versions=result["rule_versions"],
            breakdown=result["breakdown"], rule_version=result["rule_version"],
            model_version=result["model_version"], status=result["status"],
            status_note=result["status_note"], mode=result["mode"],
            computed_by=self.user_id,
            contains_test_data=bool(getattr(item, "contains_test_data", True)) if item else True,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        result["calculation_id"] = row.id
        result["computed_at"] = row.computed_at.isoformat() if row.computed_at else None
        return result

    # ------------------------------------------------------------ 历史与情景
    def history(self, item_id: int, *, mode: str | None = None, limit: int = 20) -> list[DutyCalculation]:
        q = (self.db.query(DutyCalculation)
             .filter(DutyCalculation.org_id == self.org_id,
                     DutyCalculation.item_id == item_id))
        if mode:
            q = q.filter(DutyCalculation.mode == mode)
        return q.order_by(DutyCalculation.id.desc()).limit(limit).all()

    def simulate(self, *, item_id: int, as_of: date | None = None, hs_code: str | None = None,
                 declared_value: float | None = None,
                 dest_country: str | None = None) -> dict:
        """未来政策情景试算：用指定生效日的规则算，不写正式成本。"""
        res = self.calculate(item_id=item_id, hs_code=hs_code, dest_country=dest_country,
                             declared_value=declared_value, as_of=as_of, mode="FORECAST")
        res["note"] = ("FORECAST 试算：只用于情景对比，不写正式成本快照；"
                       "正式成本请走统一重算入口（ACTUAL）")
        return res

    def latest(self, item_id: int, mode: str = "ACTUAL") -> DutyCalculation | None:
        return (self.db.query(DutyCalculation)
                .filter(DutyCalculation.org_id == self.org_id,
                        DutyCalculation.item_id == item_id,
                        DutyCalculation.mode == mode)
                .order_by(DutyCalculation.id.desc()).first())


__all__ = ["DutyService", "DUTY_ORDER", "DEFAULT_BASIS", "EXCLUDED_FROM_LANDED",
           "MODEL_VERSION", "CALC_STATUS", "DUTY_RULE_STATUS", "CALC_STATUS"]
