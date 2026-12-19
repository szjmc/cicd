"""D5 四情景（OPTIMISTIC / BASELINE / PESSIMISTIC / EXTREME）—— 服务层。

设计要点（对应提示词 D5）：

1. **默认参数外置**：四套假设来自 `scenario_profiles`（按业务线 + 版本 + 生效时间），
   成本服务本身不再内置默认值；`strategy.SCENARIO_DEFAULTS` 仅在「库表为空」时作为
   一次性引导默认值被写入，写入后即以库表为准。
2. **8 类默认参数**：物流、采购、原材料、汇率、关税、平台费、售价、广告
   （`SCENARIO_KEYS`）。这些是**假设**，永远不进 `cost_parameters`（正式成本参数。
3. **`NORMAL → BASELINE` 兼容**：老的 `NORMAL` 名称按 `BASELINE` 处理（只做名称映射，
   不改变数值），避免历史页面/脚本直接报错。
4. **具体政策事件优先**：`source_event_ids` 里已核实（ACTUAL + APPROVED）的事件会覆盖
   同维度的通用默认假设（例如美国关税 25% 覆盖 `tariff_pct` 默认值），并在结果里标明
   `precedence=EVENT_OVERRIDE`；未审批事件不参与计算，只列出原因。
5. **只做模拟**：写入 `scenario_runs`（`value_type=SIMULATED`），**任何路径都不改
   `cost_parameters` / 正式成本快照**；`effective_date` 决定取哪一版假设。
6. **参数快照**：每次模拟都把「用了哪一版情景配置 + 哪一版成本参数 + 哪些事件」写进
   `assumptions`，事后可追溯复算。
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from app.agents.product_selection import strategy as strategy_engine
from app.agents.product_selection.pricing import CostInput
from app.models.d1d7 import ScenarioProfile
from app.models.env_dynamics import EnvEvent, ScenarioRun
from app.models.selection_pipeline import SelectionCostModel, SelectionItem

MODEL_VERSION = "scenario-sim/1.0.0"
BUSINESS_LINE = "SELECTION"

# 8 类默认参数（假设，不是成本参数）
SCENARIO_KEYS = ("logistics_pct", "purchase_pct", "raw_material_pct", "fx_pct",
                 "tariff_pct", "platform_fee_pct", "price_pct", "ad_pct")

SCENARIO_NAMES = ("OPTIMISTIC", "BASELINE", "PESSIMISTIC", "EXTREME")
ALIASES = {"NORMAL": "BASELINE"}

LABELS = {
    "OPTIMISTIC": "乐观情景", "BASELINE": "基准情景",
    "PESSIMISTIC": "悲观情景", "EXTREME": "极端情景", "CUSTOM": "自定义情景",
}
KEY_LABELS = {
    "logistics_pct": "物流费用变化", "purchase_pct": "采购价格变化",
    "raw_material_pct": "原材料价格变化", "fx_pct": "汇率变化",
    "tariff_pct": "关税变化", "platform_fee_pct": "平台费用变化",
    "price_pct": "售价变化", "ad_pct": "广告成本变化（占售价）",
}

# 引导默认值：仅当库表为空时写入一次。基准情景一律 0（基准不做假设）。
BOOTSTRAP_DEFAULTS = {
    "BASELINE": {k: 0.0 for k in SCENARIO_KEYS},
    "OPTIMISTIC": {"logistics_pct": -0.08, "purchase_pct": -0.05, "raw_material_pct": -0.03,
                   "fx_pct": -0.02, "tariff_pct": 0.0, "platform_fee_pct": 0.0,
                   "price_pct": 0.05, "ad_pct": 0.0},
    "PESSIMISTIC": {"logistics_pct": 0.15, "purchase_pct": 0.10, "raw_material_pct": 0.08,
                    "fx_pct": 0.04, "tariff_pct": 0.10, "platform_fee_pct": 0.02,
                    "price_pct": -0.05, "ad_pct": 0.03},
    "EXTREME": {"logistics_pct": 0.40, "purchase_pct": 0.25, "raw_material_pct": 0.20,
                "fx_pct": 0.10, "tariff_pct": 0.30, "platform_fee_pct": 0.05,
                "price_pct": -0.10, "ad_pct": 0.08},
}

# 成本参数键 → 情景维度（具体政策事件覆盖通用默认时用）
PARAM_TO_SCENARIO = {
    "first_leg": "logistics_pct", "last_leg": "logistics_pct",
    "fulfillment_fee": "logistics_pct", "storage_share": "logistics_pct",
    "fx_rate": "fx_pct", "tariff_rate": "tariff_pct", "unit_cost": "purchase_pct",
    "transit_days": "logistics_pct",
}

RISK_BANDS = ((30, "LOW"), (55, "MEDIUM"), (75, "HIGH"), (101, "CRITICAL"))
RISK_LABELS = {"LOW": "低", "MEDIUM": "中", "HIGH": "高", "CRITICAL": "极高"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _f(v) -> float | None:
    return float(v) if v is not None else None


def canonical_name(name: str | None) -> str:
    """`NORMAL → BASELINE`；未知名称原样返回（供上层报错）。"""
    n = (name or "").strip().upper()
    return ALIASES.get(n, n)


def risk_level(score: int | None) -> str | None:
    if score is None:
        return None
    for bound, level in RISK_BANDS:
        if score < bound:
            return level
    return "CRITICAL"


class ScenarioService:
    """情景配置（版本化）+ 四情景模拟（只读正式数据，只写模拟结果）。"""

    def __init__(self, db: Session, org_id: int, user_id: int | None = None,
                 user_name: str | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.user_name = user_name

    # ------------------------------------------------------------ 配置
    def ensure_defaults(self, business_line: str = BUSINESS_LINE) -> dict:
        """幂等：库里一个情景都没有时，把 4 套引导默认值写成 v1 配置。"""
        created = []
        for name in SCENARIO_NAMES:
            exists = (self.db.query(ScenarioProfile)
                      .filter(ScenarioProfile.org_id == self.org_id,
                              ScenarioProfile.business_line == business_line,
                              ScenarioProfile.name == name)
                      .first())
            if exists:
                continue
            self.db.add(ScenarioProfile(
                org_id=self.org_id, name=name, label=LABELS[name],
                business_line=business_line,
                params=dict(BOOTSTRAP_DEFAULTS[name]), is_default=(name == "BASELINE"),
                version=1, effective_from=_now(), status="ACTIVE",
                reason="初始化引导默认值（之后以库表为准，不再读取代码里的默认值）",
                changed_by=self.user_id, contains_test_data=True,
            ))
            created.append(name)
        if created:
            self.db.commit()
        return {"created": created, "business_line": business_line,
                "note": "已存在的情景不会被覆盖" if created else "四情景配置已存在，未改动"}

    def profiles(self, *, as_of: date | None = None,
                 business_line: str = BUSINESS_LINE) -> dict:
        """返回每个情景「当前生效」的版本（按 effective_date 取，不是简单取最新）。"""
        self.ensure_defaults(business_line)
        as_of_dt = _now()
        if as_of is not None:
            as_of_dt = datetime(as_of.year, as_of.month, as_of.day, tzinfo=timezone.utc)
        out: dict[str, dict] = {}
        for name in SCENARIO_NAMES:
            row = (self.db.query(ScenarioProfile)
                   .filter(ScenarioProfile.org_id == self.org_id,
                           ScenarioProfile.business_line == business_line,
                           ScenarioProfile.name == name,
                           ScenarioProfile.status == "ACTIVE",
                           ScenarioProfile.effective_from <= as_of_dt)
                   .order_by(ScenarioProfile.version.desc())
                   .first())
            if row is None:
                continue
            out[name] = {
                "name": name, "label": row.label or LABELS[name],
                "profile_id": row.id, "version": row.version,
                "effective_from": row.effective_from.isoformat() if row.effective_from else None,
                "params": {k: float((row.params or {}).get(k) or 0.0) for k in SCENARIO_KEYS},
                "is_default": row.is_default, "reason": row.reason,
            }
        return out

    def set_params(self, name: str, params: dict, *, reason: str,
                   effective_date: date | None = None,
                   business_line: str = BUSINESS_LINE) -> dict:
        """改情景假设 = 新版本；旧版本置 SUPERSEDED，记录前后值与修改人/原因。"""
        name = canonical_name(name)
        if name not in SCENARIO_NAMES and name != "CUSTOM":
            raise ValueError(f"情景名只能是 {SCENARIO_NAMES} 或 CUSTOM（收到 {name}）")
        if not (reason or "").strip():
            raise ValueError("修改情景默认参数必须填写原因（审计要求）")
        bad = [k for k in params if k not in SCENARIO_KEYS]
        if bad:
            raise ValueError(f"未知情景参数 {bad}，只能是 {list(SCENARIO_KEYS)}")
        clean = {}
        for k, v in params.items():
            v = float(v)
            if not (-0.95 <= v <= 5):
                raise ValueError(f"{k}={v} 超出合理区间 [-0.95, 5]")
            clean[k] = v
        if name == "BASELINE" and any(abs(v) > 1e-9 for v in clean.values()):
            raise ValueError("基准情景（BASELINE）必须是 0 假设；具体的政策事件请用 "
                             "source_event_ids 传入，不要写进基准默认值")

        today = date.today()
        is_future = effective_date is not None and effective_date > today
        current = self.profiles(as_of=effective_date, business_line=business_line).get(name)
        before = dict(current["params"]) if current else {k: 0.0 for k in SCENARIO_KEYS}
        merged = {**before, **clean}
        maxrow = (self.db.query(ScenarioProfile)
                  .filter(ScenarioProfile.org_id == self.org_id,
                          ScenarioProfile.business_line == business_line,
                          ScenarioProfile.name == name)
                  .order_by(ScenarioProfile.version.desc()).first())
        version = (maxrow.version + 1) if maxrow else 1
        if current is not None and not is_future:
            # 立即生效才取代现行版本；未来生效的版本与现行版本并存，
            # 到生效日再按 effective_from 取到它（不能提前把今天的配置顶掉）
            (self.db.query(ScenarioProfile)
             .filter(ScenarioProfile.org_id == self.org_id,
                     ScenarioProfile.business_line == business_line,
                     ScenarioProfile.name == name,
                     ScenarioProfile.status == "ACTIVE",
                     ScenarioProfile.effective_from <= _now())
             .update({"status": "SUPERSEDED"}, synchronize_session=False))
        row = ScenarioProfile(
            org_id=self.org_id, name=name, label=LABELS.get(name, name),
            business_line=business_line, params=merged, is_default=(name == "BASELINE"),
            version=version, effective_from=(_now() if effective_date is None else
                                             datetime(effective_date.year, effective_date.month,
                                                      effective_date.day, tzinfo=timezone.utc)),
            status="ACTIVE", reason=reason[:500], changed_by=self.user_id,
            contains_test_data=True,
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return {"name": name, "profile_id": row.id, "version": version,
                "before": before, "after": merged, "changed": clean,
                "effective_from": row.effective_from.isoformat(), "reason": reason}

    def history(self, *, name: str | None = None,
                business_line: str = BUSINESS_LINE) -> list[ScenarioProfile]:
        q = (self.db.query(ScenarioProfile)
             .filter(ScenarioProfile.org_id == self.org_id,
                     ScenarioProfile.business_line == business_line))
        if name:
            q = q.filter(ScenarioProfile.name == canonical_name(name))
        return q.order_by(ScenarioProfile.name, ScenarioProfile.version.desc()).all()

    # ------------------------------------------------------------ 假设解析
    def resolve(self, *, as_of: date | None = None, overrides: dict | None = None,
                source_event_ids: list[int] | None = None,
                business_line: str = BUSINESS_LINE) -> dict:
        """把「配置版本 + 用户覆盖 + 具体政策事件」合成最终假设，并留参数快照。"""
        base_profiles = self.profiles(as_of=as_of, business_line=business_line)
        if not base_profiles:
            raise ValueError("情景配置为空：请先初始化或写入四情景默认参数")

        scenarios: dict[str, dict] = {}
        for name, prof in base_profiles.items():
            scenarios[name] = {k: float(prof["params"].get(k) or 0.0) for k in SCENARIO_KEYS}
        sources: dict[str, dict] = {
            name: {k: f"scenario_profiles#{prof['profile_id']} v{prof['version']}"
                   for k in SCENARIO_KEYS}
            for name, prof in base_profiles.items()
        }

        # 用户覆盖（页面/表单临时假设）：只影响本次模拟，不落库
        user_overrides: list[dict] = []
        for raw_name, vals in (overrides or {}).items():
            name = canonical_name(raw_name)
            if name not in scenarios:
                raise ValueError(f"不支持的覆盖情景 {raw_name}（可用 {list(scenarios)}）")
            if not isinstance(vals, dict):
                raise ValueError(f"情景 {raw_name} 的覆盖值必须是对象")
            for k, v in vals.items():
                if k not in SCENARIO_KEYS:
                    raise ValueError(f"未知情景参数 {k}，只能是 {list(SCENARIO_KEYS)}")
                if k in SCENARIO_KEYS:
                    scenarios[name][k] = float(v)
                    sources[name][k] = "user_override"
                    user_overrides.append({"scenario": name, "key": k, "value": float(v)})

        # 具体政策事件优先：覆盖同维度的通用默认假设
        events_applied, events_skipped = [], []
        for eid in (source_event_ids or []):
            ev = self.db.get(EnvEvent, eid)
            if ev is None or ev.org_id != self.org_id:
                events_skipped.append({"event_id": eid, "why": "事件不存在或不属于当前组织"})
                continue
            key = PARAM_TO_SCENARIO.get(getattr(ev, "suggested_param_key", None) or "")
            if key is None:
                events_skipped.append({"event_id": eid, "why":
                                       f"事件参数键 {getattr(ev, 'suggested_param_key', None)} "
                                       "无法映射到情景维度，未应用"})
                continue
            state = getattr(ev, "event_state", None)
            approval = getattr(ev, "event_approval_status", None)
            if state != "ACTUAL" or approval != "APPROVED":
                events_skipped.append({"event_id": eid, "why":
                                       f"事件状态 {state}/{approval}：未核实或未审批，"
                                       "不进入情景假设（不猜测）"})
                continue
            if ev.change_pct is None:
                events_skipped.append({"event_id": eid, "why": "事件未给出变化幅度，不猜测"})
                continue
            value = float(ev.change_pct)
            for name in scenarios:
                scenarios[name][key] = value
                sources[name][key] = f"event#{ev.id}（{ev.object_name or ev.event_type}）"
            events_applied.append({"event_id": ev.id, "key": key, "value": value,
                                   "precedence": "EVENT_OVERRIDE",
                                   "object_name": ev.object_name,
                                   "event_state": state, "approval": approval})

        snapshot = [{"name": p["name"], "profile_id": p["profile_id"], "version": p["version"],
                     "effective_from": p["effective_from"], "params": p["params"]}
                    for p in base_profiles.values()]
        return {
            "scenarios": scenarios, "sources": sources,
            "profile_snapshot": snapshot,
            "overrides": user_overrides,
            "events_applied": events_applied, "events_skipped": events_skipped,
            "effective_date": (as_of or date.today()).isoformat(),
            "model_version": MODEL_VERSION,
        }

    # ------------------------------------------------------------ 模拟
    def _base_input(self, item: SelectionItem, payload: dict) -> tuple[CostInput, dict]:
        model = (self.db.query(SelectionCostModel)
                 .filter(SelectionCostModel.item_id == item.id)
                 .order_by(SelectionCostModel.id.desc()).first())
        if model is None:
            raise ValueError(f"商品 {item.asin} 还没有利润测算记录，先做测算再模拟")
        base = CostInput(
            mode=model.mode,
            selling_price=float(payload.get("selling_price") or model.selling_price or 0) or None,
            price_currency=model.price_currency, fx_rate=_f(model.fx_rate),
            unit_cost=_f(model.unit_cost), first_leg=_f(model.first_leg),
            last_leg=_f(model.last_leg), fulfillment_fee=_f(model.fulfillment_fee),
            storage_share=_f(model.storage_share), ad_reserve=_f(model.ad_reserve),
            ad_plan=("NONE" if (_f(model.ad_reserve) or 0) == 0 else "RESERVE_10PCT")
            if model.ad_reserve is not None else "UNKNOWN",
            platform_fee_rate=_f(model.platform_fee_rate),
            threshold=float(payload.get("threshold") or model.threshold or 0.30),
            contains_test_data=model.contains_test_data,
            test_fields=list(model.test_fields or []),
        )
        meta = {"cost_model_id": model.id, "computed_at": model.computed_at.isoformat()
                if model.computed_at else None, "mode": model.mode}
        return base, meta

    def _scenario_rows(self, sim: dict, assets: dict) -> dict:
        """把 simulate 的原始结果整理成业务口径：成本/净利润/净利率/变化幅度/风险/推荐。"""
        baseline = sim["results"].get("BASELINE") or {}
        rows = {}
        for name, r in sim["results"].items():
            margin = r.get("margin")
            cost = r.get("total_cost")
            profit = r.get("gross_profit")
            base_cost, base_profit, base_margin = (baseline.get("total_cost"),
                                                   baseline.get("gross_profit"),
                                                   baseline.get("margin"))
            cost_delta = (None if cost is None or base_cost is None
                          else round(cost - base_cost, 4))
            cost_delta_pct = (None if cost_delta is None or not base_cost
                              else round(cost_delta / base_cost, 6))
            profit_delta = (None if profit is None or base_profit is None
                            else round(profit - base_profit, 4))
            profit_delta_pct = (None if profit_delta is None or not base_profit
                                else round(profit_delta / abs(base_profit), 6))
            margin_delta = (None if margin is None or base_margin is None
                            else round(margin - base_margin, 6))
            level = risk_level(r.get("risk_score"))
            rows[name] = {
                "scenario": name, "label": LABELS.get(name, name),
                "assumptions": r.get("assumptions"),
                "assumption_sources": assets["sources"].get(name),
                "selling_price": r.get("selling_price"),
                "total_cost": cost, "net_profit": profit, "net_margin": margin,
                "margin_before": base_margin,
                "vs_baseline": {"cost_delta": cost_delta, "cost_delta_pct": cost_delta_pct,
                                "profit_delta": profit_delta,
                                "profit_delta_pct": profit_delta_pct,
                                "margin_delta": margin_delta},
                "risk_score": r.get("risk_score"), "risk_level": level,
                "risk_level_label": RISK_LABELS.get(level) if level else None,
                "passes_threshold": r.get("passes_threshold"),
                "breakeven_price": r.get("breakeven_price"),
                "missing_inputs": r.get("missing_inputs"),
                "recommendation": self._recommendation(name, margin, r, assets),
            }
        return rows

    @staticmethod
    def _recommendation(name: str, margin: float | None, r: dict, assets: dict) -> str:
        if margin is None:
            return "关键成本缺项，本情景无法给出结论（不按 0 计算）"
        thr = assets.get("threshold") or 0.30
        if name == "EXTREME":
            if r.get("passes_threshold"):
                return f"极端情景仍能守住 {margin:.1%}（门槛 {thr:.0%}），可维持策略并把该情景作为压力测试基线"
            return (f"极端情景净利率 {margin:.1%} 跌破门槛：需准备替代供应商/调价预案，"
                    "或降低该 SKU 的上架优先级")
        if name == "PESSIMISTIC":
            if r.get("passes_threshold"):
                return f"悲观情景净利率 {margin:.1%} 仍达标，可正常推进但保留调价空间"
            return f"悲观情景净利率 {margin:.1%} 已跌破门槛，需重谈采购价或放弃该选品"
        if name == "OPTIMISTIC":
            return (f"乐观情景净利率 {margin:.1%}；仅作上行参考，不得据此下调定价或抬高采购预算"
                    if r.get("passes_threshold") else
                    f"乐观情景净利率仅 {margin:.1%}，说明该品本身利润空间偏薄")
        return (f"基准情景净利率 {margin:.1%}，"
                + ("达门槛，可作为正式测算口径" if r.get("passes_threshold")
                   else "未达门槛，不应进入正式测算结论"))

    def simulate(self, payload: dict) -> dict:
        """单商品四情景模拟（只写 scenario_runs，不动正式成本）。"""
        item_id = payload.get("item_id")
        item = self.db.get(SelectionItem, item_id) if item_id else None
        if item is None or item.org_id != self.org_id:
            raise LookupError(f"商品 #{item_id} 不存在")
        base, meta = self._base_input(item, payload)
        assets = self.resolve(as_of=payload.get("effective_date") and
                              date.fromisoformat(str(payload["effective_date"])),
                              overrides=payload.get("overrides"),
                              source_event_ids=payload.get("source_event_ids"))
        assets["threshold"] = base.threshold
        sim = strategy_engine.simulate(base, scenarios=assets["scenarios"],
                                       threshold=base.threshold)
        rows = self._scenario_rows(sim, assets)

        versions = self.params_versions(item)
        conclusion = "；".join(f"{LABELS.get(k, k)}：{v['recommendation']}"
                               for k, v in rows.items())
        run = ScenarioRun(
            org_id=self.org_id, created_by=self.user_id, item_id=item.id,
            asin=item.asin, title=item.title, method=(payload.get("method") or "BASE").upper(),
            base_param_versions=versions,
            assumptions={
                "threshold": base.threshold, "mode": base.mode,
                "effective_date": assets["effective_date"],
                "scenario_profiles": assets["profile_snapshot"],
                "scenario_params": assets["scenarios"],
                "overrides": assets["overrides"],
                "events_applied": assets["events_applied"],
                "events_skipped": assets["events_skipped"],
                "model_version": MODEL_VERSION,
                "note": ("假设来自 scenario_profiles 当前生效版本 + 用户覆盖 + 已核实政策事件；"
                         "默认参数只是假设，不是成本参数"),
            },
            results=rows, conclusion=conclusion[:600],
            uncertainty=("模拟结果（SIMULATED/FORECAST），不是真实经营结果；未写入正式成本，"
                         "参数快照见 assumptions.scenario_profiles / base_param_versions。"),
            inputs_source=(f"selection_cost_models#{meta['cost_model_id']}（{meta['computed_at']}）"),
            value_type="SIMULATED", contains_test_data=item.contains_test_data,
            data_source="TEST",
        )
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        return {"run_id": run.id, "item_id": item.id, "asin": item.asin,
                "title": item.title, "scenarios": rows, "threshold": base.threshold,
                "assumptions": run.assumptions, "conclusion": run.conclusion,
                "uncertainty": run.uncertainty, "value_type": "SIMULATED"}

    def simulate_batch(self, payload: dict) -> dict:
        """批量模拟：逐商品四情景 + 汇总（哪些商品在悲观/极端下需重评选品）。"""
        item_ids = payload.get("item_ids") or []
        if not item_ids:
            raise ValueError("批量模拟需要 item_ids（至少一个）")
        if len(item_ids) > 200:
            raise ValueError("单次批量模拟最多 200 个商品")
        rows, failed = [], []
        for iid in item_ids:
            try:
                res = self.simulate({**payload, "item_id": iid})
                rows.append(res)
            except (LookupError, ValueError) as exc:
                failed.append({"item_id": iid, "why": str(exc)})
        summary = {"requested": len(item_ids), "done": len(rows), "failed": len(failed),
                   "failures": failed}
        for name in SCENARIO_NAMES:
            below = [r["asin"] for r in rows
                     if (r["scenarios"].get(name) or {}).get("passes_threshold") is False]
            summary[f"below_threshold_{name.lower()}"] = len(below)
            summary[f"reselect_{name.lower()}"] = below[:50]
        extreme_below = summary.get("reselect_extreme") or []
        summary["needs_reselection"] = extreme_below
        summary["note"] = ("needs_reselection = 极端情景下净利率跌破门槛的商品，"
                           "建议重评选品；以上均为模拟，不改变正式成本")
        return {"summary": summary, "items": rows, "value_type": "SIMULATED"}

    def params_versions(self, item: SelectionItem | None) -> list[dict]:
        """本次模拟用到的成本参数版本（便于回溯）。"""
        from app.services.cost_parameter_service import CostParameterService
        try:
            svc = CostParameterService(self.db, self.org_id, self.user_id, self.user_name)
            keys = ["fx_rate", "first_leg", "last_leg", "fulfillment_fee",
                    "storage_share", "platform_fee_rate", "tariff_rate"]
            scoped = ({"market": item.market, "category": item.category,
                       "channel": item.fulfillment} if item else {})
            resolved = svc.resolve_many(keys, scoped)
            return [{"param_key": k, **(v if isinstance(v, dict) else {"value": v})}
                    for k, v in (resolved or {}).items()]
        except Exception:  # 参数缺失不应让模拟失败
            return []

    # ------------------------------------------------------------ 查询
    def runs(self, *, item_id: int | None = None, limit: int = 20) -> list[ScenarioRun]:
        q = self.db.query(ScenarioRun).filter(ScenarioRun.org_id == self.org_id)
        if item_id:
            q = q.filter(ScenarioRun.item_id == item_id)
        return q.order_by(ScenarioRun.id.desc()).limit(limit).all()

    def run_detail(self, run_id: int) -> ScenarioRun:
        run = self.db.get(ScenarioRun, run_id)
        if run is None or run.org_id != self.org_id:
            raise LookupError(f"模拟记录 #{run_id} 不存在")
        return run


def run_dict(run: ScenarioRun) -> dict:
    return {
        "id": run.id, "item_id": run.item_id, "asin": run.asin, "title": run.title,
        "method": run.method, "value_type": run.value_type,
        "threshold": (run.assumptions or {}).get("threshold"),
        "assumptions": run.assumptions, "base_param_versions": run.base_param_versions,
        "scenarios": run.results, "conclusion": run.conclusion,
        "uncertainty": run.uncertainty, "inputs_source": run.inputs_source,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "contains_test_data": run.contains_test_data,
    }


def profile_dict(row: ScenarioProfile) -> dict:
    return {
        "id": row.id, "name": row.name, "label": row.label,
        "business_line": row.business_line, "version": row.version,
        "status": row.status, "is_default": row.is_default,
        "params": {k: float((row.params or {}).get(k) or 0.0) for k in SCENARIO_KEYS},
        "param_labels": {k: KEY_LABELS[k] for k in (row.params or {}) if k in KEY_LABELS},
        "effective_from": row.effective_from.isoformat() if row.effective_from else None,
        "reason": row.reason, "changed_by": row.changed_by,
        "contains_test_data": row.contains_test_data,
    }


__all__ = ["ScenarioService", "run_dict", "profile_dict", "canonical_name",
           "SCENARIO_KEYS", "SCENARIO_NAMES", "ALIASES", "LABELS", "KEY_LABELS",
           "BOOTSTRAP_DEFAULTS", "RISK_LABELS", "MODEL_VERSION"]
