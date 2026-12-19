"""动态经营环境中心：数据源 / 报告解析 / 事件 / 情景 / 策略版本（需求 §2、§3、§7、§9）。

这里的每个写操作都要留痕：
- 文档 → 记 `text_hash`、来源、统计期、解析器版本；
- 事件 → 记原文摘录、判定依据、可信度依据、交叉验证说明；
- 策略 → 版本化，`ACTIVE` 必须经过审批人。
"""
from __future__ import annotations

import hashlib
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from app.agents.product_selection import strategy as strategy_engine
from app.agents.product_selection.env_agent import (SOURCE_PRIOR, credibility_for,
                                                    extract_events, impact_estimate)
from app.agents.product_selection.pricing import CostInput
from app.models.env_dynamics import (CostParameter, CostParameterVersion, EnvDocument, EnvEvent,
                                     EnvSource, ParamChangeRequest, RecalcTask, ScenarioRun,
                                     StrategyProfile)
from app.models.selection_pipeline import (SelectionCostModel, SelectionItem, SelectionOffer,
                                           SelectionRiskCheck)
from app.services.cost_parameter_service import CostParameterService

PARSER_VERSION = "rule-based/v1"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _d(v):
    return v.isoformat() if hasattr(v, "isoformat") else v


class EnvDynamicsService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None,
                 user_name: str | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.user_name = user_name
        self.params = CostParameterService(db, org_id, user_id, user_name)

    # ------------------------------------------------------------ 数据源
    def create_source(self, payload: dict) -> EnvSource:
        src = EnvSource(
            org_id=self.org_id, created_by=self.user_id,
            name=payload["name"], source_type=payload.get("source_type", "REPORT"),
            publisher=payload.get("publisher"), regions=payload.get("regions"),
            currency=payload.get("currency"), unit=payload.get("unit"),
            credibility=payload.get("credibility"), credibility_basis=payload.get("credibility_basis"),
            typical_lag_hours=payload.get("typical_lag_hours"), url=payload.get("url"),
            is_official=bool(payload.get("is_official")), active=True,
            notes=payload.get("notes"), data_source=payload.get("data_source", "TEST"),
        )
        if src.credibility is None:
            src.credibility = SOURCE_PRIOR.get(src.source_type, 0.5)
            src.credibility_basis = src.credibility_basis or f"按数据源类型先验（{src.source_type}）"
        self.db.add(src)
        self.db.commit()
        self.db.refresh(src)
        return src

    def list_sources(self) -> list[EnvSource]:
        return (self.db.query(EnvSource).filter(EnvSource.org_id == self.org_id)
                .order_by(EnvSource.id).all())

    # ------------------------------------------------------------ 文档解析
    def ingest_document(self, payload: dict) -> dict:
        text = (payload.get("raw_text") or "").strip()
        if not text:
            raise ValueError("报告正文为空，无法解析")
        src = None
        if payload.get("source_id"):
            src = self.db.get(EnvSource, payload["source_id"])
            if not src or src.org_id != self.org_id:
                raise LookupError("数据源不存在")
        text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        dup = (self.db.query(EnvDocument)
               .filter(EnvDocument.org_id == self.org_id, EnvDocument.text_hash == text_hash)
               .first())
        if dup:
            return {"document": dup, "events": [], "duplicated": True,
                    "note": f"正文与文档 #{dup.id} 完全一致（hash 相同），不重复解析"}

        doc = EnvDocument(
            org_id=self.org_id, created_by=self.user_id,
            source_id=src.id if src else None,
            title=payload.get("title") or "未命名报告",
            doc_type=payload.get("doc_type", "REPORT"),
            filename=payload.get("filename"), storage_object_id=payload.get("storage_object_id"),
            file_url=payload.get("file_url"), raw_text=text, text_hash=text_hash,
            period_start=_to_date(payload.get("period_start")),
            period_end=_to_date(payload.get("period_end")),
            valid_until=_to_date(payload.get("valid_until")),
            collected_at=_now(), parse_status="PENDING", parser_version=PARSER_VERSION,
            data_source=payload.get("data_source", "TEST"), contains_test_data=True,
        )
        self.db.add(doc)
        self.db.flush()

        source_type = src.source_type if src else payload.get("doc_type", "REPORT")
        cred = src.credibility if src else None
        raw_events = extract_events(text, source_type, cred, doc.doc_type)
        created = []
        for ev in raw_events:
            event = EnvEvent(
                org_id=self.org_id, created_by=self.user_id, doc_id=doc.id,
                source_id=src.id if src else None, **{k: v for k, v in ev.items()})
            event.data_source = doc.data_source
            event.contains_test_data = True
            # 交叉验证与可信度
            verified, note = self._cross_check(event)
            event.cross_verified = verified
            event.cross_check_note = note
            score, basis = credibility_for(source_type, cred, event.claim_type, verified)
            event.credibility, event.credibility_basis = score, basis
            items = self.params.match_items({"markets": event.apply_markets or [],
                                             "categories": event.apply_categories or [],
                                             "channels": event.apply_channels or []})
            level, impact_note = impact_estimate(
                {"change_pct": event.change_pct, "apply_markets": event.apply_markets,
                 "apply_categories": event.apply_categories}, len(items))
            event.impact_level, event.impact_note = level, impact_note
            event.affected_item_estimate = len(items)
            self.db.add(event)
            created.append(event)
        doc.parse_status = "PARSED" if created else "PARSED"
        doc.event_count = len(created)
        doc.parse_note = (f"解析出 {len(created)} 条候选事件；规则抽取，需人工确认"
                          if created else "未识别到可结构化的事件，需人工复核原文")
        doc.parse_result = {"parser": PARSER_VERSION,
                            "events": [{"type": e.event_type, "object": e.object_name,
                                        "claim": e.claim_type, "pct": e.change_pct}
                                       for e in created]}
        self.db.commit()
        for e in created:
            self.db.refresh(e)
        return {"document": doc, "events": created, "duplicated": False, "note": doc.parse_note}

    def _cross_check(self, event: EnvEvent) -> tuple[bool, str]:
        """交叉验证（§3 第 4 步）：与现行参数、同类其它事件两路比对。"""
        notes = []
        verified = False
        if event.suggested_param_key:
            scope = {"market": (event.apply_markets or [None])[0],
                     "category": (event.apply_categories or [None])[0],
                     "channel": (event.apply_channels or [None])[0]}
            cur = self.params.resolve(event.suggested_param_key, **scope)
            if cur is not None and cur.value:
                if event.change_pct is not None:
                    drift = abs(event.change_pct)
                    if drift <= 0.5:
                        verified = True
                        notes.append(f"与现行参数 v{cur.version}={cur.value} 的偏离 {drift:.1%}，在可解释区间")
                    else:
                        notes.append(f"与现行参数 v{cur.version}={cur.value} 偏离 {drift:.1%}，"
                                     f"幅度异常需人工复核")
                else:
                    notes.append(f"现行参数 v{cur.version}={cur.value} 可作为对照，但本文未给出幅度")
        others = (self.db.query(EnvEvent)
                  .filter(EnvEvent.org_id == self.org_id, EnvEvent.event_type == event.event_type,
                          EnvEvent.id != event.id).order_by(EnvEvent.id.desc()).limit(5).all())
        agree = [o for o in others if o.direction == event.direction and o.direction in ("UP", "DOWN")]
        if agree:
            verified = True
            notes.append(f"与事件 #{agree[0].id}「{agree[0].object_name}」方向一致（独立来源）")
        # 官方一手来源（海关/平台/交易所公告）本身即为可核对来源：
        # 只要正文给出了生效时间或适用范围，就不强求第二个来源。
        src = self.db.get(EnvSource, event.source_id) if event.source_id else None
        if (src is not None and src.is_official and event.claim_type == "FACT"
                and (event.effective_from is not None or event.apply_countries)):
            verified = True
            scope_bits = []
            if event.effective_from:
                scope_bits.append(f"生效日 {event.effective_from}")
            if event.apply_countries:
                scope_bits.append(f"适用 {','.join(event.apply_countries)}")
            notes.append(f"官方来源（{src.publisher or src.name}）且原文给出{'、'.join(scope_bits)}，"
                         f"按一手来源处理")
        if not notes:
            notes.append("无历史参数、无同类事件可比对 → 未通过交叉验证")
        return verified, "；".join(notes)

    def list_documents(self, limit: int = 50) -> list[EnvDocument]:
        return (self.db.query(EnvDocument).filter(EnvDocument.org_id == self.org_id)
                .order_by(EnvDocument.id.desc()).limit(limit).all())

    # ------------------------------------------------------------ 事件
    def list_events(self, *, status: str | None = None, claim_type: str | None = None,
                    event_type: str | None = None, min_credibility: float | None = None,
                    market: str | None = None, category: str | None = None,
                    keyword: str | None = None, limit: int = 100) -> list[EnvEvent]:
        """站点/类目/关键词命中在内存里判定：apply_markets / apply_categories 是 JSON 数组，
        各数据库的 JSON 包含语法不一致（MySQL JSON_CONTAINS、PG jsonb @>），
        这里按行判断保证两种库行为一致，且「未限定站点」的事件视为全站点命中。"""
        q = self.db.query(EnvEvent).filter(EnvEvent.org_id == self.org_id)
        if status:
            q = q.filter(EnvEvent.status == status)
        if claim_type:
            q = q.filter(EnvEvent.claim_type == claim_type)
        if event_type:
            q = q.filter(EnvEvent.event_type == event_type)
        if min_credibility is not None:
            q = q.filter(EnvEvent.credibility >= min_credibility)
        rows = q.order_by(EnvEvent.id.desc()).limit(limit).all()

        def hit(values, target):
            values = values or []
            return (not values) or (target in values)

        if market:
            rows = [r for r in rows if hit(r.apply_markets, market)]
        if category:
            rows = [r for r in rows if hit(r.apply_categories, category)]
        if keyword:
            k = keyword.strip().lower()
            rows = [r for r in rows
                    if k in (r.object_name or "").lower() or k in (r.change_text or "").lower()]
        return rows

    def confirm_event(self, event_id: int, note: str) -> EnvEvent:
        ev = self.db.get(EnvEvent, event_id)
        if not ev or ev.org_id != self.org_id:
            raise LookupError("事件不存在")
        if ev.claim_type != "FACT":
            raise ValueError(f"该事件被判定为 {ev.claim_type}，不能被确认为事实；"
                             f"只能作为预测/假设进入情景，不能改正式参数")
        if not (note or "").strip():
            raise ValueError("确认事实必须填写确认理由与证据出处")
        ev.status = "CONFIRMED"
        payload = dict(ev.structured_payload or {})
        payload["confirmed_by"] = self.user_name or self.user_id
        payload["confirmed_note"] = note
        payload["confirmed_at"] = _now().isoformat()
        ev.structured_payload = payload
        self.db.commit()
        return ev

    def reject_event(self, event_id: int, note: str) -> EnvEvent:
        ev = self.db.get(EnvEvent, event_id)
        if not ev or ev.org_id != self.org_id:
            raise LookupError("事件不存在")
        if not (note or "").strip():
            raise ValueError("驳回事件必须填写理由")
        ev.status = "REJECTED"
        payload = dict(ev.structured_payload or {})
        payload["rejected_note"] = note
        ev.structured_payload = payload
        self.db.commit()
        return ev

    # ------------------------------------------------------------ 情景模拟
    def run_scenarios(self, payload: dict) -> ScenarioRun:
        item = self.db.get(SelectionItem, payload["item_id"])
        if not item or item.org_id != self.org_id:
            raise LookupError("商品不存在")
        model = (self.db.query(SelectionCostModel)
                 .filter(SelectionCostModel.item_id == item.id)
                 .order_by(SelectionCostModel.id.desc()).first())
        if model is None:
            raise ValueError("该商品还没有利润测算记录，先做测算再模拟")
        base = CostInput(
            mode=model.mode, selling_price=payload.get("selling_price") or model.selling_price,
            price_currency=model.price_currency, fx_rate=model.fx_rate,
            unit_cost=model.unit_cost, first_leg=model.first_leg, last_leg=model.last_leg,
            fulfillment_fee=model.fulfillment_fee, storage_share=model.storage_share,
            ad_reserve=model.ad_reserve,
            ad_plan=("NONE" if (model.ad_reserve or 0) == 0 else "RESERVE_10PCT")
            if model.ad_reserve is not None else "UNKNOWN",
            platform_fee_rate=model.platform_fee_rate,
            threshold=float(payload.get("threshold") or model.threshold or 0.30),
            contains_test_data=model.contains_test_data,
            test_fields=list(model.test_fields or []),
        )
        method = (payload.get("method") or "BASE").upper()
        overrides = payload.get("overrides") or {}
        assumptions_extra: dict = {}
        if method == "MONTE_CARLO":
            mc = strategy_engine.monte_carlo(
                base, iterations=int(payload.get("iterations") or 400),
                seed=int(payload.get("seed") or 42), threshold=base.threshold,
                sigma=payload.get("sigma"))
            results = {"MONTE_CARLO": mc}
            conclusion = (f"净利率 P10/P50/P90 = {mc['margin_p10']}/{mc['margin_p50']}/"
                          f"{mc['margin_p90']}，跌破门槛概率 {mc['prob_below_threshold']}"
                          if mc.get("margin_p50") is not None else mc["note"])
            iterations, seed = mc["iterations"], mc["seed"]
        else:
            # D5：四情景假设来自 `scenario_profiles`（不再用代码里的默认值），
            # NORMAL 依 BASELINE 处理由 scenario_service 统一映射
            from app.services.scenario_service import ScenarioService
            assets = ScenarioService(self.db, self.org_id, self.user_id,
                                     self.user_name).resolve(overrides=overrides)
            sim = strategy_engine.simulate(base, scenarios=assets["scenarios"],
                                           threshold=base.threshold)
            assumptions_extra = {"scenario_profiles": assets["profile_snapshot"],
                                 "events_applied": assets["events_applied"]}
            results = sim["results"]
            conclusion = "；".join(f"{k}：{v['conclusion']}" for k, v in results.items())
            iterations, seed = None, None

        versions = self.params.resolve_many(
            ["fx_rate", "first_leg", "last_leg", "fulfillment_fee", "storage_share",
             "platform_fee_rate", "tariff_rate"],
            {"market": item.market, "category": item.category, "channel": item.fulfillment})
        run = ScenarioRun(
            org_id=self.org_id, created_by=self.user_id, item_id=item.id, asin=item.asin,
            title=item.title, method=method, base_param_versions=versions,
            assumptions={"threshold": base.threshold, "mode": base.mode,
                         "overrides": overrides, **assumptions_extra,
                         "note": "假设由用户设定或采用系统默认；默认值不等于市场共识"},
            results=results, conclusion=conclusion,
            uncertainty=("模拟结果，不是真实经营结果；输入来自历史测算记录与现行参数版本，"
                         "参数版本见 base_param_versions；缺项路径被排除而非填零。"),
            inputs_source=f"selection_cost_models#{model.id}（{model.computed_at:%Y-%m-%d %H:%M}）+ "
                          f"cost_parameters 现行版本",
            iterations=iterations, seed=seed, value_type="SIMULATED",
            contains_test_data=model.contains_test_data, data_source="TEST",
        )
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        return run

    # ------------------------------------------------------------ 策略版本
    def create_strategy(self, payload: dict) -> StrategyProfile:
        weights = payload.get("weights") or dict(strategy_engine.DEFAULT_WEIGHTS)
        total = sum(weights.values()) or 1
        weights = {k: round(v / total, 4) for k, v in weights.items()}
        last = (self.db.query(StrategyProfile)
                .filter(StrategyProfile.org_id == self.org_id,
                        StrategyProfile.business_line == payload.get("business_line", "SELECTION"))
                .order_by(StrategyProfile.version.desc()).first())
        sp = StrategyProfile(
            org_id=self.org_id, created_by=self.user_id,
            name=payload.get("name") or "选品策略",
            business_line=payload.get("business_line", "SELECTION"),
            country=payload.get("country"), market=payload.get("market"),
            category=payload.get("category"), channel=payload.get("channel"),
            version=(last.version + 1) if last else 1,
            margin_threshold=float(payload.get("margin_threshold") or 0.30),
            weights=weights,
            hard_gates=payload.get("hard_gates") or {
                "margin_threshold": "净利率必须达标，综合评分不得绕过",
                "cost_completeness": "关键成本缺项时不得出达标结论",
                "compliance": "HIGH 级合规线索必须人工/法务确认",
                "fulfillment_known": "发货模式未知不得判定适用口径",
            },
            rules=payload.get("rules") or {},
            status="DRAFT", change_note=payload.get("change_note"),
            data_source="TEST",
        )
        self.db.add(sp)
        self.db.commit()
        self.db.refresh(sp)
        return sp

    def submit_strategy(self, sid: int) -> StrategyProfile:
        sp = self.db.get(StrategyProfile, sid)
        if not sp or sp.org_id != self.org_id:
            raise LookupError("策略不存在")
        if sp.status not in ("DRAFT", "PENDING"):
            raise ValueError(f"状态 {sp.status} 不能提交审批")
        sp.status = "PENDING"
        self.db.commit()
        return sp

    def approve_strategy(self, sid: int, note: str) -> StrategyProfile:
        sp = self.db.get(StrategyProfile, sid)
        if not sp or sp.org_id != self.org_id:
            raise LookupError("策略不存在")
        if sp.status != "PENDING":
            raise ValueError(f"状态 {sp.status} 不能审批")
        if not (note or "").strip():
            raise ValueError("策略启用必须填写审批理由")
        # 同一业务线同范围的旧 ACTIVE 版本退役
        olds = (self.db.query(StrategyProfile)
                .filter(StrategyProfile.org_id == self.org_id,
                        StrategyProfile.business_line == sp.business_line,
                        StrategyProfile.status == "ACTIVE").all())
        for old in olds:
            old.status = "RETIRED"
        sp.status = "ACTIVE"
        sp.approved_by = self.user_id
        sp.approved_by_name = self.user_name
        sp.approved_at = _now()
        sp.change_note = note
        self.db.commit()
        self.db.refresh(sp)
        return sp

    def active_strategy(self, business_line: str = "SELECTION") -> StrategyProfile | None:
        return (self.db.query(StrategyProfile)
                .filter(StrategyProfile.org_id == self.org_id,
                        StrategyProfile.business_line == business_line,
                        StrategyProfile.status == "ACTIVE")
                .order_by(StrategyProfile.version.desc()).first())

    # ------------------------------------------------------------ 评分预览
    def score_items(self, business_line: str = "SELECTION", run_id: int | None = None,
                    limit: int = 20) -> dict:
        sp = self.active_strategy(business_line)
        threshold = sp.margin_threshold if sp else 0.30
        weights = sp.weights if sp else strategy_engine.DEFAULT_WEIGHTS
        q = self.db.query(SelectionItem).filter(SelectionItem.org_id == self.org_id)
        if run_id:
            q = q.filter(SelectionItem.run_id == run_id)
        items = q.order_by(SelectionItem.id).limit(limit).all()
        out = []
        for it in items:
            offers = self.db.query(SelectionOffer).filter(SelectionOffer.item_id == it.id).all()
            risks = self.db.query(SelectionRiskCheck).filter(SelectionRiskCheck.item_id == it.id).all()
            model = (self.db.query(SelectionCostModel)
                     .filter(SelectionCostModel.item_id == it.id)
                     .order_by(SelectionCostModel.id.desc()).first())
            out.append(strategy_engine.score_item(
                it, offers=offers, risks=risks, cost_model=model,
                weights=weights, margin_threshold=threshold))
        blocked = [r for r in out if r["verdict"] == "BLOCKED"]
        return {"strategy": _strategy_dict(sp) if sp else None, "results": out,
                "summary": {"scored": len(out), "blocked": len(blocked),
                            "passed": len([r for r in out if r["verdict"] == "PASS"]),
                            "review": len([r for r in out if r["verdict"] == "REVIEW"]),
                            "note": "硬性阻断优先于综合评分：利润不达标/成本缺项/合规 HIGH 一律 BLOCKED"}}

    # ------------------------------------------------------------ 利润率历史
    def profit_history(self, item_id: int) -> dict:
        item = self.db.get(SelectionItem, item_id)
        if not item or item.org_id != self.org_id:
            raise LookupError("商品不存在")
        models = (self.db.query(SelectionCostModel)
                  .filter(SelectionCostModel.item_id == item_id)
                  .order_by(SelectionCostModel.computed_at).all())
        tasks = (self.db.query(RecalcTask)
                 .filter(RecalcTask.org_id == self.org_id)
                 .order_by(RecalcTask.id).all())
        points = [{
            "at": _d(m.computed_at), "source": f"cost_model#{m.id}",
            "margin": m.margin, "total_cost": m.total_cost, "passes_threshold": m.passes_threshold,
            "threshold": m.threshold, "missing_inputs": m.missing_inputs,
            "param_versions": m.rules, "operator_id": m.operator_id,
            "change_reason": "初始测算",
        } for m in models]
        for t in tasks:
            for row in _task_items(t):
                if row.get("item_id") != item_id:
                    continue
                points.append({
                    "at": _d(t.finished_at or t.started_at),
                    "source": f"recalc#{t.id}",
                    "margin": row.get("new_margin"), "total_cost": row.get("new_cost"),
                    "passes_threshold": row.get("new_passes"), "threshold": None,
                    "missing_inputs": row.get("new_missing_inputs"),
                    "param_versions": t.param_versions,
                    "change_reason": t.reason,
                    "old_margin": row.get("old_margin"),
                    "rank_change": row.get("rank_change"),
                })
        points.sort(key=lambda p: p["at"] or "")
        return {"item_id": item_id, "asin": item.asin, "title": item.title,
                "points": points, "count": len(points)}

    # ------------------------------------------------------------ 概览
    def overview(self) -> dict:
        events = self.list_events(limit=500)
        pending_events = [e for e in events if e.status in ("NEW", "CONFIRMED")]
        reqs = (self.db.query(ParamChangeRequest)
                .filter(ParamChangeRequest.org_id == self.org_id).all())
        params = (self.db.query(CostParameter)
                  .filter(CostParameter.org_id == self.org_id,
                          CostParameter.approval_status == "APPROVED").all())
        tasks = (self.db.query(RecalcTask).filter(RecalcTask.org_id == self.org_id)
                 .order_by(RecalcTask.id.desc()).limit(20).all())
        last_task = tasks[0] if tasks else None
        return {
            "counts": {
                "sources": self.db.query(EnvSource).filter(EnvSource.org_id == self.org_id).count(),
                "documents": self.db.query(EnvDocument).filter(EnvDocument.org_id == self.org_id).count(),
                "events": len(events),
                "events_new": len([e for e in events if e["status"] == "NEW"]) if events and isinstance(events[0], dict) else len([e for e in events if e.status == "NEW"]),
                "events_pending": len(pending_events),
                "events_forecast_only": len([e for e in events if e.status == "FORECAST_ONLY"]),
                "param_requests_pending": len([r for r in reqs if r.status == "PENDING"]),
                "param_requests_blocked": len([r for r in reqs if r.status == "PENDING" and r.blocked_reason]),
                "params_active": len([p for p in params if p.is_current]),
                "params_forecast": len([p for p in params if p.value_type == "FORECAST"]),
                "recalc_tasks": self.db.query(RecalcTask).filter(RecalcTask.org_id == self.org_id).count(),
                "below_threshold_now": last_task.below_threshold_count if last_task else 0,
                "scenarios": self.db.query(ScenarioRun).filter(ScenarioRun.org_id == self.org_id).count(),
            },
            "latest_recalc": _recalc_dict(last_task, detail=False) if last_task else None,
            "strategy": _strategy_dict(self.active_strategy("SELECTION")),
            "rnd_strategy": _strategy_dict(self.active_strategy("RND")),
            "credibility_gate": 0.60,
            "notice": ("疫情式「一次分析定全年」不适用于跨境：成本参数按版本+有效期管理，"
                       "预测值只能进 FORECAST 层；未审批信息不会影响正式测算。"),
        }


def _to_date(v):
    if not v:
        return None
    if isinstance(v, date) and not isinstance(v, datetime):
        return v
    if isinstance(v, datetime):
        return v.date()
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


# ------------------------------------------------------------------ 序列化
def source_dict(s: EnvSource | None) -> dict | None:
    if s is None:
        return None
    return {"id": s.id, "name": s.name, "source_type": s.source_type, "publisher": s.publisher,
            "regions": s.regions, "credibility": s.credibility,
            "credibility_basis": s.credibility_basis, "is_official": s.is_official,
            "url": s.url, "typical_lag_hours": s.typical_lag_hours}


def document_dict(d: EnvDocument, with_text: bool = False) -> dict:
    return {"id": d.id, "title": d.title, "doc_type": d.doc_type, "filename": d.filename,
            "source_id": d.source_id, "storage_object_id": d.storage_object_id,
            "file_url": d.file_url, "period_start": _d(d.period_start),
            "period_end": _d(d.period_end), "valid_until": _d(d.valid_until),
            "collected_at": _d(d.collected_at), "parse_status": d.parse_status,
            "parse_note": d.parse_note, "parser_version": d.parser_version,
            "event_count": d.event_count, "text_hash": (d.text_hash or "")[:12],
            "raw_text": d.raw_text if with_text else None,
            "contains_test_data": d.contains_test_data}


def event_dict(e: EnvEvent) -> dict:
    return {
        "id": e.id, "event_type": e.event_type, "object_name": e.object_name,
        "change_text": e.change_text, "direction": e.direction, "change_pct": e.change_pct,
        "change_value": e.change_value, "currency": e.currency, "unit": e.unit,
        "apply_countries": e.apply_countries, "apply_markets": e.apply_markets,
        "apply_categories": e.apply_categories, "apply_channels": e.apply_channels,
        "apply_routes": e.apply_routes, "effective_from": _d(e.effective_from),
        "claim_type": e.claim_type, "claim_evidence": e.claim_evidence,
        "credibility": e.credibility, "credibility_basis": e.credibility_basis,
        "cross_verified": e.cross_verified, "cross_check_note": e.cross_check_note,
        "impact_level": e.impact_level, "impact_note": e.impact_note,
        "affected_item_estimate": e.affected_item_estimate, "status": e.status,
        "suggested_param_key": e.suggested_param_key,
        "doc_id": e.doc_id, "source_id": e.source_id,
        "structured_payload": e.structured_payload,
        # —— D1 新增（事实状态与审批状态分开返回，前端不再靠 status 猜）——
        "event_state": e.event_state,
        "event_approval_status": e.event_approval_status,
        "source_tier": e.source_tier,
        "credibility_breakdown": e.credibility_breakdown,
        "verification_gaps": e.verification_gaps,
        "require_second_source": e.require_second_source,
        "second_source_ok": e.second_source_ok,
        "policy_json": e.policy_json,
        "applicable_ok": e.applicable_ok,
        "applicable_note": e.applicable_note,
        "approved_by": e.approved_by,
        "approved_at": _d(e.approved_at),
        "event_version": e.version,
        "state_changed_at": _d(e.state_changed_at),
    }


def param_dict(p: CostParameter | None) -> dict | None:
    if p is None:
        return None
    return {"id": p.id, "param_key": p.param_key, "scope_sig": p.scope_sig,
            "country": p.country, "market": p.market, "category": p.category,
            "channel": p.channel, "route": p.route, "value": p.value,
            "currency": p.currency, "unit": p.unit, "value_type": p.value_type,
            "version": p.version, "approval_status": p.approval_status,
            "is_current": p.is_current, "effective_from": _d(p.effective_from),
            "effective_to": _d(p.effective_to), "credibility": p.credibility,
            "evidence": p.evidence, "event_id": p.event_id,
            "approved_at": _d(p.approved_at), "approved_by": p.approved_by}


def request_dict(r: ParamChangeRequest) -> dict:
    return {"id": r.id, "event_id": r.event_id, "param_key": r.param_key,
            "scope": r.scope, "old_value": r.old_value, "proposed_value": r.proposed_value,
            "proposed_value_type": r.proposed_value_type, "currency": r.currency,
            "unit": r.unit, "effective_from": _d(r.effective_from),
            "requested_by_type": r.requested_by_type, "requested_at": _d(r.requested_at),
            "reason": r.reason, "evidence": r.evidence, "credibility": r.credibility,
            "impact": r.impact, "status": r.status, "blocked_reason": r.blocked_reason,
            "decided_by_name": r.decided_by_name, "decided_at": _d(r.decided_at),
            "decision_note": r.decision_note, "result_param_id": r.result_param_id}


def _task_items(t) -> list:
    """recalc_tasks.items 存成 {"count": N, "sample": [...]} 时只取明细数组，别拿 dict 的 key 当行用。"""
    v = getattr(t, "items", None)
    if isinstance(v, dict):
        rows = v.get("sample") or []
        return [r for r in rows if isinstance(r, dict)]
    return [r for r in (v or []) if isinstance(r, dict)]


def _recalc_dict(t: RecalcTask | None, detail: bool = True) -> dict | None:
    if t is None:
        return None
    out = {"id": t.id, "trigger_type": t.trigger_type, "trigger_event_id": t.trigger_event_id,
           "trigger_request_id": t.trigger_request_id, "reason": t.reason, "scope": t.scope,
           "param_versions": t.param_versions, "affected_item_count": t.affected_item_count,
           "below_threshold_count": t.below_threshold_count, "status": t.status,
           "started_at": _d(t.started_at), "finished_at": _d(t.finished_at),
           "contains_test_data": t.contains_test_data}
    if detail:
        out["items"] = _task_items(t)
    else:
        out["top_crossed"] = [r for r in _task_items(t) if r.get("crossed_down")][:5]
    return out


def _strategy_dict(s: StrategyProfile | None) -> dict | None:
    if s is None:
        return None
    return {"id": s.id, "name": s.name, "business_line": s.business_line, "version": s.version,
            "margin_threshold": s.margin_threshold, "weights": s.weights,
            "hard_gates": s.hard_gates, "status": s.status, "market": s.market,
            "category": s.category, "channel": s.channel,
            "approved_by_name": s.approved_by_name, "approved_at": _d(s.approved_at),
            "change_note": s.change_note}


def scenario_dict(s: ScenarioRun) -> dict:
    return {"id": s.id, "item_id": s.item_id, "asin": s.asin, "title": s.title,
            "method": s.method, "assumptions": s.assumptions, "results": s.results,
            "conclusion": s.conclusion, "uncertainty": s.uncertainty,
            "inputs_source": s.inputs_source, "base_param_versions": s.base_param_versions,
            "iterations": s.iterations, "seed": s.seed, "value_type": s.value_type,
            "contains_test_data": s.contains_test_data}


def version_dict(v: CostParameterVersion) -> dict:
    return {"id": v.id, "param_id": v.param_id, "param_key": v.param_key, "version": v.version,
            "old_value": v.old_value, "new_value": v.new_value,
            "old_value_type": v.old_value_type, "new_value_type": v.new_value_type,
            "change_pct": v.change_pct, "reason": v.reason, "evidence": v.evidence,
            "source_event_id": v.source_event_id, "request_id": v.request_id,
            "operator_name": v.operator_name, "approver_name": v.approver_name,
            "approved_at": _d(v.approved_at)}
