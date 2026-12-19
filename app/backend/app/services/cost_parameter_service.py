"""动态成本参数：解析、版本化、审批、事件驱动重算（需求 §4、§6、§8）。

设计要点（都是需求里明确写死的）：

- **解析要按范围来**：同一 `param_key` 在不同国家/站点/类目/渠道/航线可以有不同值，
  取「最具体且仍在有效期内、已审批的 ACTUAL 版本」。取不到 = 未知，返回 None。
- **预测不能改正式参数**：`FORECAST / OPINION / UNVERIFIED` 或可信度 < 0.6 的东西，
  审批后也只能落 `value_type='FORECAST'` 的旁路参数，`is_current` 永远 False，
  不可能被正式测算取到（§3 末段、§8、§9-8）。
- **版本不可覆盖**：每次变更新建一条 `CostParameter`，旧版本置 `is_current=False` +
  `superseded_by`，并在 `cost_parameter_versions` 留一条含操作人/审批人/理由/证据的记录。
- **重算只算该算的**：按事件范围（国家/站点/类目/渠道）先筛商品，再逐条用**新旧参数**
  各算一遍，记录旧利润率、新利润率、排名变化与原因（§6）。
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.models.env_dynamics import (CostParameter, CostParameterVersion,
                                     EnvEvent, EnvSource, ParamChangeRequest, RecalcTask)
from app.models.selection_pipeline import SelectionItem

# 事件参数键 → 测算输入字段（重算时按这个映射改成本项）
PARAM_TO_FIELD = {
    "first_leg": "first_leg",
    "last_leg": "last_leg",
    "fulfillment_fee": "fulfillment_fee",
    "storage_share": "storage_share",
    "fx_rate": "fx_rate",
    "platform_fee_rate": "platform_fee_rate",
    "unit_cost": "unit_cost",
}
# 相对变化的参数（按比例乘），其余按「加绝对值」处理
MULTIPLICATIVE = {"first_leg", "last_leg", "fulfillment_fee", "storage_share", "fx_rate",
                  "platform_fee_rate", "unit_cost", "tariff_rate"}

PARAM_LABELS = {
    "fx_rate": "汇率（1 USD = ? CNY）",
    "first_leg": "头程运费（单件，CNY）",
    "last_leg": "尾程运费（单件，CNY）",
    "fulfillment_fee": "FBA 配送费（单件，CNY）",
    "storage_share": "仓储费分摊（单件，CNY）",
    "platform_fee_rate": "平台抽点比例",
    "tariff_rate": "关税税率（作用于申报货值）",
    "unit_cost": "拿货价（单件，CNY）",
    "transit_days": "航线时效（天）",
}

# 可信度闸门：低于这个分数只允许进 FORECAST 层
# D3：阈值不再硬编码在这里 —— 真实取值来自 `credibility_rules` 表
# （`app/services/credibility_service.py`）。这里仅保留「规则表为空」时的引导默认值，
# `CostParameterService` 内部一律走 `self._gate_for(event)`。
from app.services.credibility_service import (DEFAULT_GATE as CREDIBILITY_GATE,  # noqa: E402
                                              resolve_gate as credibility_resolve)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def scope_sig(param_key: str, country: str | None = None, market: str | None = None,
              category: str | None = None, channel: str | None = None,
              route: str | None = None, asin: str | None = None) -> str:
    parts = [param_key, country or "*", market or "*", category or "*",
             channel or "*", route or "*", asin or "*"]
    return "|".join(parts)


class CostParameterService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None,
                 user_name: str | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.user_name = user_name

    # ------------------------------------------------------------ 解析
    def _candidates(self, param_key: str, as_of: date, value_type: str = "ACTUAL"):
        q = (self.db.query(CostParameter)
             .filter(CostParameter.org_id == self.org_id,
                     CostParameter.param_key == param_key,
                     CostParameter.is_current.is_(True),
                     CostParameter.approval_status == "APPROVED",
                     CostParameter.value_type == value_type))
        rows = q.all()
        out = []
        for p in rows:
            if p.effective_from and p.effective_from > as_of:
                continue
            if p.effective_to and p.effective_to < as_of:
                continue
            out.append(p)
        return out

    @staticmethod
    def _specificity(p: CostParameter, country, market, category, channel, route,
                     asin=None) -> int | None:
        """返回匹配度；None 表示不匹配该范围。空值视为通配，ASIN 最具体。"""
        score = 0
        for value, actual, weight in ((getattr(p, "asin", None), asin, 16),
                                      (p.country, country, 8), (p.market, market, 6),
                                      (p.category, category, 4), (p.channel, channel, 4),
                                      (p.route, route, 3)):
            if value in (None, ""):
                continue
            if actual is None or value != actual:
                return None
            score += weight
        return score

    def resolve(self, param_key: str, *, country: str | None = None, market: str | None = None,
                category: str | None = None, channel: str | None = None,
                route: str | None = None, asin: str | None = None,
                as_of: date | None = None, value_type: str = "ACTUAL") -> CostParameter | None:
        as_of = as_of or date.today()
        if country is None and market:
            country = market          # 本系统站点码同时用于国家维度，缺省时用站点兜底
        best: tuple[int, int, CostParameter] | None = None
        for p in self._candidates(param_key, as_of, value_type):
            spec = self._specificity(p, country, market, category, channel, route, asin)
            if spec is None:
                continue
            cand = (spec, p.version or 0, p)
            if best is None or cand[:2] > best[:2]:
                best = cand
        return best[2] if best else None

    def resolve_many(self, keys: list[str], scope: dict, as_of: date | None = None) -> dict:
        out = {}
        for k in keys:
            p = self.resolve(k, as_of=as_of, **scope)
            out[k] = ({"value": p.value, "version": p.version, "param_id": p.id,
                       "value_type": p.value_type, "credibility": p.credibility,
                       "source_id": p.source_id}
                      if p else {"value": None, "version": None, "param_id": None,
                                 "value_type": None, "credibility": None, "source_id": None})
        return out

    # ------------------------------------------------------------ 事件 → 变更申请
    def propose_from_event(self, event: EnvEvent) -> ParamChangeRequest:
        key = event.suggested_param_key
        if not key:
            raise ValueError("该事件没有可映射的成本参数，无法生成参数变更申请")
        scope = {
            "country": (event.apply_countries or [None])[0],
            "market": (event.apply_markets or [None])[0],
            "category": (event.apply_categories or [None])[0],
            "channel": (event.apply_channels or [None])[0],
            "route": (event.apply_routes or [None])[0],
        }
        sig = scope_sig(key, **scope)
        current = self.resolve(key, as_of=date.today(), **scope)
        old_value = current.value if current else None

        # 新值口径：ABS_RATE（如关税税率）用原文绝对值；其余一律按相对涨幅换算。
        # 引用金额（整柜价/整机价）永远不当作单件参数值——这是最容易出错的地方。
        semantics = (event.structured_payload or {}).get("value_semantics", "PCT")
        new_value = None
        if semantics == "ABS_RATE" and event.change_value is not None:
            new_value = float(event.change_value)
        elif event.change_pct is not None and old_value is not None:
            # 参数值在 MySQL 里是 Numeric → 回读为 Decimal，必须转 float 再换算
            new_value = round(float(old_value) * (1 + float(event.change_pct)), 6)

        gate = self._gate_for(event)
        value_type = self.decide_value_type(event, gate)
        blocked = self.blocked_reason(event, value_type, gate)
        src = self.db.get(EnvSource, event.source_id) if event.source_id else None
        evidence = (f"事件 #{event.id}｜{event.object_name}｜原文：{(event.change_text or '')[:300]}"
                    f"｜来源：{src.name if src else '未登记'}")

        req = ParamChangeRequest(
            org_id=self.org_id, event_id=event.id, param_key=key, scope_sig=sig, scope=scope,
            old_value=old_value, old_param_id=current.id if current else None,
            proposed_value=new_value, proposed_value_type=value_type,
            currency=event.currency or (current.currency if current else None),
            unit=event.unit or (current.unit if current else None),
            effective_from=event.effective_from or date.today(),
            requested_by_type="AI", requested_by=self.user_id,
            reason=f"{event.object_name}：{event.direction or 'UNKNOWN'} "
                   f"{'%.2f%%' % (event.change_pct * 100) if event.change_pct is not None else '幅度未知'}",
            evidence=evidence, credibility=event.credibility,
            impact=self._impact(event), status="PENDING", blocked_reason=blocked,
            data_source=event.data_source,
        )
        self.db.add(req)
        event.status = "CONVERTED"
        self.db.commit()
        self.db.refresh(req)
        return req

    def propose(self, payload: dict) -> ParamChangeRequest:
        """人工/流程驱动的参数变更申请（不带事件）。

        与 `propose_from_event` 的区别：来源不是公告事件，而是人工核价、报价审核、
        财务汇率录入等；`requested_by_type=HUMAN`，但**仍然必须走审批**才生效。
        """
        key = payload.get("param_key")
        if key not in PARAM_LABELS:
            raise ValueError(f"未知参数键 {key}，可选：{', '.join(PARAM_LABELS)}")
        scope = {k: payload.get(k) for k in ("country", "market", "category", "channel",
                                             "route", "asin")}
        sig = scope_sig(key, **scope)
        current = self.resolve(key, as_of=date.today(), **scope)
        old_value = current.value if current else None
        req = ParamChangeRequest(
            org_id=self.org_id, event_id=payload.get("event_id"),
            param_key=key, scope_sig=sig, scope=scope,
            old_value=old_value, old_param_id=current.id if current else None,
            proposed_value=payload.get("value"),
            proposed_value_type=payload.get("value_type") or "ACTUAL",
            currency=payload.get("currency") or (current.currency if current else None),
            unit=payload.get("unit") or (current.unit if current else None),
            effective_from=payload.get("effective_from") or date.today(),
            requested_by_type="HUMAN", requested_by=self.user_id,
            reason=payload.get("reason") or f"人工变更参数 {key}",
            evidence=payload.get("evidence"),
            credibility=payload.get("credibility"),
            impact=payload.get("impact"),
            status="PENDING",
            blocked_reason=None,
            data_source=payload.get("data_source") or "TEST",
        )
        self.db.add(req)
        self.db.commit()
        self.db.refresh(req)
        return req

    def _gate_for(self, event: EnvEvent) -> float:
        """按事件类别 + 来源等级解析闸门（D3 配置化）。"""
        try:
            return credibility_resolve(
                self.db, self.org_id, getattr(event, "event_type", None),
                getattr(event, "source_tier", None))["gate"]
        except Exception:      # 配置表不可用时不阻断主流程，退回引导默认值
            return CREDIBILITY_GATE

    @staticmethod
    def decide_value_type(event: EnvEvent, gate: float | None = None) -> str:
        """只有「事实 + 交叉验证 + 可信度过闸」才允许进 ACTUAL 正式参数层。

        `gate` 由调用方从配置中心解析后传入；不传时用引导默认值（单测/引导场景）。
        """
        gate = CREDIBILITY_GATE if gate is None else gate
        if (event.claim_type == "FACT" and event.cross_verified
                and (event.credibility or 0) >= gate):
            return "ACTUAL"
        return "FORECAST"

    @staticmethod
    def blocked_reason(event: EnvEvent, value_type: str, gate: float | None = None) -> str | None:
        gate = CREDIBILITY_GATE if gate is None else gate
        if value_type == "ACTUAL":
            return None
        reasons = []
        if event.claim_type != "FACT":
            reasons.append(f"声明性质为 {event.claim_type}（非事实）")
        if not event.cross_verified:
            reasons.append("未通过交叉验证")
        if (event.credibility or 0) < gate:
            reasons.append(f"可信度 {event.credibility:.2f} < 闸门 {gate:.2f}")
        return "；".join(reasons) + " → 只能写入 FORECAST 旁路参数，不得覆盖正式成本参数"

    def _impact(self, event: EnvEvent) -> dict:
        items = self.match_items(scope_from_event(event))
        return {
            "affected_items": len(items),
            "markets": event.apply_markets or [],
            "categories": event.apply_categories or [],
            "channels": event.apply_channels or [],
            "change_pct": event.change_pct,
        }

    # ------------------------------------------------------------ 审批
    def approve(self, request_id: int, note: str, approver_name: str | None = None) -> dict:
        req = self.db.get(ParamChangeRequest, request_id)
        if not req or req.org_id != self.org_id:
            raise LookupError("变更申请不存在")
        if req.status != "PENDING":
            raise ValueError(f"申请状态为 {req.status}，不能重复审批")
        if not (note or "").strip():
            raise ValueError("审批必须填写理由，否则审计链不完整")
        if req.proposed_value is None:
            raise ValueError("新参数值缺失（原文未给出幅度），不能审批")
        if req.proposed_value_type == "ACTUAL" and req.blocked_reason:
            raise ValueError(f"该申请不满足写入正式参数的条件：{req.blocked_reason}")

        scope = req.scope or {}
        # 只取代「同范围」的现行参数：US/SEA 的变更不得把全局通配参数顶掉，
        # 否则「取不到范围参数」会连带把通用参数也弄丢（未知 ≠ 没有基准）。
        current = (self.db.query(CostParameter)
                   .filter(CostParameter.org_id == self.org_id,
                           CostParameter.scope_sig == req.scope_sig,
                           CostParameter.is_current.is_(True),
                           CostParameter.value_type == "ACTUAL",
                           CostParameter.approval_status == "APPROVED")
                   .order_by(CostParameter.version.desc()).first())
        if current is None and req.old_param_id:
            cand = self.db.get(CostParameter, req.old_param_id)
            if cand is not None and cand.scope_sig == req.scope_sig:
                current = cand
        maxv = (self.db.query(CostParameter)
                .filter(CostParameter.org_id == self.org_id,
                        CostParameter.param_key == req.param_key)
                .order_by(CostParameter.version.desc()).first())
        version = (current.version + 1) if current else ((maxv.version + 1) if maxv else 1)

        param = CostParameter(
            org_id=self.org_id, param_key=req.param_key, scope_sig=req.scope_sig,
            asin=scope.get("asin"), country=scope.get("country"), market=scope.get("market"),
            category=scope.get("category"), channel=scope.get("channel"),
            route=scope.get("route"), value=req.proposed_value, currency=req.currency,
            unit=req.unit, value_type=req.proposed_value_type,
            event_id=req.event_id, evidence=req.evidence, credibility=req.credibility,
            effective_from=req.effective_from or date.today(),
            version=version, approval_status="APPROVED",
            approved_by=self.user_id, approved_at=_now(),
            # 旁路（FORECAST）参数永不 is_current，正式测算取不到（§9-8）
            is_current=(req.proposed_value_type == "ACTUAL"),
            data_source=req.data_source,
        )
        self.db.add(param)
        self.db.flush()

        if req.proposed_value_type == "ACTUAL" and current is not None:
            current.is_current = False
            current.approval_status = "SUPERSEDED"
            current.superseded_by = param.id
            self.db.add(CostParameterVersion(
                org_id=self.org_id, param_id=current.id, param_key=current.param_key,
                scope_sig=current.scope_sig, version=current.version,
                old_value=current.value, new_value=param.value,
                old_value_type=current.value_type, new_value_type=param.value_type,
                change_pct=(round((param.value - current.value) / current.value, 4)
                            if current.value else None),
                reason=f"被 v{version} 取代（申请 #{req.id}）", evidence=req.evidence,
                source_event_id=req.event_id, request_id=req.id,
                operator_id=self.user_id, operator_name=self.user_name,
                approver_id=self.user_id, approver_name=approver_name or self.user_name,
                approved_at=_now(), data_source=req.data_source))

        self.db.add(CostParameterVersion(
            org_id=self.org_id, param_id=param.id, param_key=param.param_key,
            scope_sig=param.scope_sig, version=version,
            old_value=req.old_value, new_value=param.value,
            old_value_type=None, new_value_type=param.value_type,
            change_pct=(round((param.value - req.old_value) / req.old_value, 4)
                        if req.old_value else None),
            reason=note, evidence=req.evidence, source_event_id=req.event_id,
            request_id=req.id, operator_id=req.requested_by, operator_name="AI 建议",
            approver_id=self.user_id, approver_name=approver_name or self.user_name,
            approved_at=_now(), data_source=req.data_source))

        req.status = "APPROVED"
        req.decided_by = self.user_id
        req.decided_by_name = approver_name or self.user_name
        req.decided_at = _now()
        req.decision_note = note
        req.result_param_id = param.id
        if req.event_id:
            ev = self.db.get(EnvEvent, req.event_id)
            if ev:
                ev.status = "APPLIED" if param.is_current else "FORECAST_ONLY"
        self.db.commit()
        self.db.refresh(param)

        task = None
        if param.is_current:
            task = self.recalc_for_param(param, request=req)
        return {"param": param, "request": req, "recalc_task": task}

    def reject(self, request_id: int, note: str, approver_name: str | None = None) -> ParamChangeRequest:
        req = self.db.get(ParamChangeRequest, request_id)
        if not req or req.org_id != self.org_id:
            raise LookupError("变更申请不存在")
        if req.status != "PENDING":
            raise ValueError(f"申请状态为 {req.status}，不能重复审批")
        if not (note or "").strip():
            raise ValueError("驳回必须填写理由")
        req.status = "REJECTED"
        req.decided_by = self.user_id
        req.decided_by_name = approver_name or self.user_name
        req.decided_at = _now()
        req.decision_note = note
        if req.event_id:
            ev = self.db.get(EnvEvent, req.event_id)
            if ev:
                ev.status = "REJECTED"
        self.db.commit()
        return req

    # ------------------------------------------------------------ 影响范围与重算
    def match_items(self, scope: dict) -> list[SelectionItem]:
        q = self.db.query(SelectionItem).filter(SelectionItem.org_id == self.org_id)
        markets = [m for m in (scope.get("markets") or []) if m]
        cats = [c for c in (scope.get("categories") or []) if c]
        chans = [c for c in (scope.get("channels") or []) if c]
        if markets:
            q = q.filter(SelectionItem.market.in_(markets))
        if cats:
            q = q.filter(or_(*[SelectionItem.category.ilike(f"%{c}%") for c in cats]))
        if chans:
            cost_chans = [c for c in chans if c in ("FBA", "FBM")]
            if cost_chans:
                q = q.filter(SelectionItem.fulfillment.in_(cost_chans))
        return q.order_by(SelectionItem.id).all()

    # 参数键 → 统一重算引擎的事件类型（8 类），保证「一个引擎」而不是两套算法
    _PARAM_EVENT = {
        "unit_cost": "SUPPLIER_PRICE_CHANGED",
        "tariff_rate": "TARIFF_CHANGED",
        "fx_rate": "FX_CHANGED",
        "first_leg": "LOGISTICS_PRICE_CHANGED",
        "last_leg": "LOGISTICS_PRICE_CHANGED",
        "fulfillment_fee": "LOGISTICS_PRICE_CHANGED",
        "storage_share": "LOGISTICS_PRICE_CHANGED",
        "platform_fee_rate": "STRATEGY_UPDATED",
        "transit_days": "LOGISTICS_PRICE_CHANGED",
    }

    def recalc_for_event(self, event: EnvEvent, reason: str | None = None,
                         force: bool = False) -> RecalcTask:
        """事件驱动重算 → 统一引擎（12 步、幂等、快照留痕）。"""
        from app.services.recalc_engine import RecalcEngine
        etype = self._PARAM_EVENT.get(event.suggested_param_key or "", "RISK_EVENT_APPROVED")
        out = RecalcEngine(self.db, self.org_id, self.user_id, self.user_name).trigger(
            etype, event.id, calculation_mode="ACTUAL",
            reason=reason or f"{event.object_name} 触发重算", run_async=False, force=force,
            event_payload={"param_key": event.suggested_param_key,
                           "change_pct": event.change_pct,
                           "change_value": event.change_value,
                           "apply_markets": event.apply_markets,
                           "apply_categories": event.apply_categories,
                           "apply_channels": event.apply_channels},
        )
        return out["task"]

    def recalc_for_param(self, param: CostParameter, request: ParamChangeRequest | None = None,
                         item_ids: list[int] | None = None) -> RecalcTask:
        """参数审批驱动重算 → 统一引擎，单品级参数只重算该 ASIN。"""
        from app.services.recalc_engine import RecalcEngine
        if request is None:
            raise ValueError("参数重算必须关联已审批的变更申请（审计链要求）")
        if getattr(param, "asin", None):
            # 单品级参数只重算该商品，不无差别重算
            items = (self.db.query(SelectionItem)
                     .filter(SelectionItem.org_id == self.org_id,
                             SelectionItem.asin == param.asin).all())
        elif item_ids:
            items = (self.db.query(SelectionItem)
                     .filter(SelectionItem.org_id == self.org_id,
                             SelectionItem.id.in_(item_ids)).all())
        else:
            scope = {"markets": [param.market] if param.market else None,
                     "categories": [param.category] if param.category else None,
                     "channels": [param.channel] if param.channel else None}
            items = self.match_items(scope)
        etype = self._PARAM_EVENT.get(param.param_key, "RISK_EVENT_APPROVED")
        out = RecalcEngine(self.db, self.org_id, self.user_id, self.user_name).trigger(
            etype, request.id,
            affected_product_ids=[it.id for it in items] or None,
            calculation_mode="ACTUAL",
            reason=f"参数 {param.param_key} 更新为 v{param.version}（{param.value}）后重算",
            run_async=False, param_ids=[param.id],
            event_payload={"param_key": param.param_key,
                           "change_pct": None, "change_value": param.value},
        )
        return out["task"]

def _scope_matches(scope: dict, item) -> bool:
    """商品是否落在参数/事件范围内。空值通配；类目按包含匹配。"""
    checks = (
        ("asin", getattr(item, "asin", None), lambda a, b: a == b),
        ("market", getattr(item, "market", None), lambda a, b: a == b),
        ("channel", getattr(item, "fulfillment", None), lambda a, b: a == b),
        ("category", getattr(item, "category", None),
         lambda a, b: (a or "").lower() in (b or "").lower() or (b or "").lower() in (a or "").lower()),
    )
    for key, item_value, cmp in checks:
        wanted = scope.get(key)
        if wanted in (None, ""):
            continue
        if not cmp(str(wanted), str(item_value)):
            return False
    return True


def scope_from_event(event: EnvEvent) -> dict:
    """事件适用范围 → 商品筛选条件（空 = 不限）。"""
    return {"markets": event.apply_markets or [], "categories": event.apply_categories or [],
            "channels": event.apply_channels or []}
