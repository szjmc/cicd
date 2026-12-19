"""统一成本重算引擎（D1–D7 第十节）。

一个入口，八类事件：

```python
trigger_cost_recalculation(event_type, event_id, affected_product_ids=None,
                           calculation_mode="ACTUAL")
```

设计要点（每条对应提示词里的一条硬要求）：

| 要求 | 实现 |
| --- | --- |
| 幂等 / 不重复建任务 | `recalc_tasks.event_key = "event_type:event_id:mode"` + 唯一索引；重复触发返回 `idempotency_hit=True` 的原任务 |
| 异步 / 可重试 | 复用 `task_center`（线程池 + `AsyncTask` + `TaskLog`），任务类型 `RECALC_COST` |
| 可暂停 / 可取消 | `recalc_tasks.status` 的 `PAUSED` / `CANCELLED`；执行前与每个商品之间检查状态 |
| 批量 / 可指定商品 | `affected_product_ids`；为空时按事件范围（国家/类目/渠道/ASIN）匹配 |
| 快照留痕 | 每个商品写 `product_cost_snapshots` + `product_profit_snapshots`，带 `param_versions` / `trigger_*` / `model_version` |
| FORECAST 不覆盖 ACTUAL | 快照按 `mode` 分行，`is_current` 只在同一 mode 内互斥；FORECAST 任务永远不碰 ACTUAL 行 |
| ACTUAL 必须已审批 | 事件要么已 APPROVED，要么参数变更申请已 APPROVED；否则自动降级为 FORECAST 并写明原因 |
| 缺数据不猜 | 没有历史测算记录、汇率/成本缺项 → 记录 `skipped` 原因，快照写 NULL，不填 0 |

12 步流程见 `_run()` 的注释。
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.agents.product_selection.pricing import CostInput, compute_cost
from app.models.d1d7 import (RECALC_EVENT_TYPES, DutyCalculation, ProductCostSnapshot,
                             ProductProfitSnapshot, RECALC_STATUS)
from app.models.env_dynamics import (CostParameter, EnvEvent, ParamChangeRequest,
                                     RecalcTask)
from app.models.selection_pipeline import SelectionCostModel, SelectionItem
from app.services import strategy_config, task_center

logger = logging.getLogger(__name__)

MODEL_VERSION = "recalc-engine/1.0.0"
TASK_TYPE = "RECALC_COST"

#: 触发事件类型 → 需要的审批对象说明（用于落日志，便于回答「谁批的」）
EVENT_TYPE_LABEL = {
    "TARIFF_CHANGED": "关税政策变更",
    "SUPPLIER_PRICE_CHANGED": "供应商报价变更",
    "LOGISTICS_PRICE_CHANGED": "物流价格变更",
    "FX_CHANGED": "汇率变更",
    "RAW_MATERIAL_CHANGED": "原材料价格变更",
    "SCENARIO_UPDATED": "情景参数更新",
    "STRATEGY_UPDATED": "策略更新",
    "RISK_EVENT_APPROVED": "风险事件审批通过",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _dec(value):
    """float → Decimal 边界收敛（新表金额是 NUMERIC，不能塞 float）。"""
    if value is None:
        return None
    from decimal import Decimal
    if isinstance(value, Decimal):
        return value
    return Decimal(str(round(float(value), 6)))


def event_key(event_type: str, event_id: int, mode: str) -> str:
    return f"{event_type}:{event_id}:{mode}"


class RecalcEngine:
    """统一重算引擎（每个实例绑定一个 org + 一次请求的调用者）。"""

    def __init__(self, db: Session, org_id: int, user_id: int | None = None,
                 user_name: str | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.user_name = user_name

    # ------------------------------------------------------------ 入口
    def trigger(self, event_type: str, event_id: int,
                affected_product_ids: list[int] | None = None,
                calculation_mode: str = "ACTUAL", *, reason: str | None = None,
                force: bool = False, run_async: bool = True,
                event_payload: dict | None = None,
                param_ids: list[int] | None = None) -> dict:
        """统一入口：校验 → 幂等 → 建任务 → （异步或同步）执行。"""
        if event_type not in RECALC_EVENT_TYPES:
            raise ValueError(f"不支持的事件类型 {event_type}，"
                             f"可选：{', '.join(RECALC_EVENT_TYPES)}")
        if calculation_mode not in ("ACTUAL", "FORECAST"):
            raise ValueError("calculation_mode 只能是 ACTUAL 或 FORECAST")

        key = event_key(event_type, event_id, calculation_mode)
        existing = (self.db.query(RecalcTask)
                    .filter(RecalcTask.org_id == self.org_id,
                            RecalcTask.event_key == key).first())
        if existing and not force and existing.status in ("PENDING", "RUNNING", "SUCCESS", "PAUSED"):
            existing.idempotency_hit = True
            self.db.commit()
            return {"task": existing, "idempotency_hit": True,
                    "dedupe_reason": f"同一事件已建任务 #{existing.id}（{existing.status}），"
                                     f"不重复建任务；如需强制重算请 force=true"}
        if existing and force:
            # 强制重算：沿用同一行（幂等键唯一，杜绝「同一事件无限建任务」），
            # 上一轮结果留在快照里（快照只追加），本行记录重跑次数与原因。
            existing.status = "PENDING"
            existing.finished_at = None
            existing.attempts = (existing.attempts or 0) + 1
            existing.idempotency_hit = False
            existing.reason = (existing.reason or "") + f"｜强制重跑：{reason or '未填原因'}"
            self.db.commit()
            self.db.refresh(existing)
            if existing.async_task_id:
                from app.models.task import AsyncTask
                at = self.db.get(AsyncTask, existing.async_task_id)
                if at:
                    task_center.add_log(self.db, at,
                                        f"强制重跑（第 {existing.attempts} 次）：{reason or '未填原因'}")
                    task_center.run_task_async(at.id) if run_async else self.run(existing.id)
            else:
                self.run(existing.id)
            self.db.refresh(existing)
            return {"task": existing, "async_task_id": existing.async_task_id,
                    "idempotency_hit": False, "mode": existing.mode, "downgrade_note": None}

        mode = calculation_mode
        downgrade_note = None
        if mode == "ACTUAL":
            ok, why = self._actual_allowed(event_type, event_id)
            if not ok:
                mode = "FORECAST"
                downgrade_note = f"降级为 FORECAST：{why}"

        # event_id 是多态的：可能是 env_events 行，也可能是 param_change_requests 行
        # （参数审批驱动重算）。trigger_event_id 有外键指向 env_events，
        # 传错就会 1452 外键失败——所以按「真实指向哪张表」分别落两个列。
        trigger_event_id = None
        trigger_request_id = None
        if event_type not in ("SUPPLIER_PRICE_CHANGED", "FX_CHANGED"):
            ev = self.db.get(EnvEvent, event_id)
            if ev is not None and ev.org_id == self.org_id:
                trigger_event_id = event_id
            else:
                req = (self.db.query(ParamChangeRequest)
                       .filter(ParamChangeRequest.org_id == self.org_id,
                               ParamChangeRequest.id == event_id).first())
                if req is not None:
                    trigger_request_id = event_id

        task = RecalcTask(
            org_id=self.org_id, trigger_type="EVENT", event_type=event_type,
            event_key=event_key(event_type, event_id, mode),
            # FX_CHANGED 的事件主体是 exchange_rate_history 行，不是 env_events：
            # trigger_event_id 有外键指向 env_events，这里留空，汇率 id 记在 scope 里
            trigger_event_id=trigger_event_id, trigger_request_id=trigger_request_id,
            mode=mode, reason=reason or f"{EVENT_TYPE_LABEL.get(event_type, event_type)} 触发重算",
            affected_product_ids=affected_product_ids, status="PENDING",
            started_at=_now(), attempts=0,
            contains_test_data=True, data_source="TEST",
            param_versions=[{"note": downgrade_note}] if downgrade_note else None,
            scope={"event_type": event_type, "event_id": event_id,
                   "fx_rate_id": (event_id if event_type == "FX_CHANGED" else None),
                   "requested_mode": calculation_mode, "effective_mode": mode,
                   "param_ids": param_ids or [],
                   "payload": event_payload or {}},
        )
        self.db.add(task)
        self.db.commit()
        self.db.refresh(task)

        # 异步任务（可追踪 / 重试 / 取消）
        async_task = task_center.create_task(
            self.db, self.org_id, self.user_id, TASK_TYPE,
            name=f"成本重算 #{task.id}（{EVENT_TYPE_LABEL.get(event_type, event_type)}）",
            payload={"recalc_task_id": task.id, "mode": mode},
        )
        task.async_task_id = async_task.id
        self.db.commit()
        task_center.add_log(self.db, async_task,
                            f"重算任务 #{task.id} 已建；事件 {event_type}#{event_id}；模式 {mode}"
                            + (f"；{downgrade_note}" if downgrade_note else ""))

        if run_async:
            task_center.run_task_async(async_task.id)
        else:
            self.run(task.id)
        self.db.refresh(task)
        return {"task": task, "async_task_id": async_task.id,
                "idempotency_hit": False, "mode": mode, "downgrade_note": downgrade_note}

    # ------------------------------------------------------------ 审批校验
    def _actual_allowed(self, event_type: str, event_id: int) -> tuple[bool, str]:
        """ACTUAL 计算的准入门槛：事件/申请必须已审批通过。"""
        if event_type == "FX_CHANGED":
            # D7：汇率事件以 `exchange_rate_history` 行本身为准（不是 EnvEvent）
            from app.models.d1d7 import ExchangeRateHistory
            rate = self.db.get(ExchangeRateHistory, event_id)
            if rate is None or rate.org_id != self.org_id:
                return False, f"找不到汇率记录 #{event_id}"
            if rate.status != "VALID":
                return False, (f"汇率状态 {rate.status}（{rate.status_note or '未通过有效性检查'}），"
                               "不得写入正式成本")
            change = abs(float(rate.change_rate or 0))
            high = float(strategy_config.thresholds_for_fx(
                self.db, self.org_id, pair=f"{rate.base_ccy}/{rate.quote_ccy}")["high_risk"])
            approved = bool((rate.raw_payload or {}).get("manual_review_approved"))
            if change > high and not approved:
                return False, (f"波动 {change:.2%} 超过高风险线 {high:.0%}，"
                               "需人工复核通过后才能重算（当前只允许 FORECAST）")
            return True, ""
        ev = self.db.get(EnvEvent, event_id) if event_type != "SUPPLIER_PRICE_CHANGED" else None
        if ev is not None and ev.org_id != self.org_id:
            return False, "事件不属于当前组织"
        if ev is not None:
            state = getattr(ev, "event_state", None)
            approval = getattr(ev, "event_approval_status", None)
            if approval != "APPROVED":
                return False, f"事件审批状态为 {approval or '未设置'}，未通过审批的事件不得写入正式成本"
            if state != "ACTUAL":
                return False, f"事件事实状态为 {state or '未设置'}，非 ACTUAL 只能是预测假设"
            return True, ""
        req = (self.db.query(ParamChangeRequest)
               .filter(ParamChangeRequest.org_id == self.org_id,
                       ParamChangeRequest.id == event_id).first())
        if req is None:
            return False, f"找不到事件/变更申请 #{event_id}，无法确认审批状态"
        if req.status != "APPROVED":
            return False, f"变更申请状态为 {req.status}，未经审批的参数不得写入正式成本"
        return True, ""

    # ------------------------------------------------------------ 执行（12 步）
    def run(self, recalc_task_id: int) -> RecalcTask:
        task = self.db.get(RecalcTask, recalc_task_id)
        if task is None or task.org_id != self.org_id:
            raise LookupError(f"重算任务 #{recalc_task_id} 不存在")
        if task.status == "CANCELLED":
            return task
        if task.status == "PAUSED":
            return task
        task.status = "RUNNING"
        task.attempts = (task.attempts or 0) + 1
        self.db.commit()
        async_task = self.db.get(__import__("app.models.task", fromlist=["AsyncTask"]).AsyncTask,
                                 task.async_task_id) if task.async_task_id else None
        try:
            # 1-2 步：解析目标商品（显式 ids 优先，否则按事件范围匹配）
            items, scope_info = self._resolve_targets(task)
            # 3 步：记录参数版本（哪些参数/事件被应用）
            changes, param_versions = self._build_changes(task)
            param_note = changes.pop("_note", None)
            if param_note:
                task.scope = {**(task.scope or {}), "param_note": param_note}
            rows, skipped, cost_rows, profit_rows = [], [], [], []
            applied_count = 0
            for it in items:
                # 4 步：中途可暂停/取消
                self.db.refresh(task)
                if task.status in ("CANCELLED", "PAUSED"):
                    task_center.add_log(self.db, async_task,
                                        f"任务在商品 {it.asin} 处被 {task.status}") if async_task else None
                    break
                model = (self.db.query(SelectionCostModel)
                         .filter(SelectionCostModel.item_id == it.id)
                         .order_by(SelectionCostModel.id.desc()).first())
                if model is None:
                    skipped.append({"item_id": it.id, "asin": it.asin,
                                    "why": "无历史测算记录，缺成本输入（不猜）"})
                    continue
                # 5-6 步：取输入并应用变化
                base = self._inputs_from_model(model)
                new_inputs, applied = self._apply(changes, base, it, param_versions)
                applied_count += applied
                # 7 步：算成本与利润
                res = compute_cost(new_inputs)
                # 8 步：D2 关税（有则叠加，无则留空并注明）
                duty = self._duty_amount(it, base, task.mode)
                old_res = compute_cost(base)
                # 9-10 步：写快照
                cost_snap = self._write_cost_snapshot(it, task, new_inputs, res, duty)
                profit_snap = self._write_profit_snapshot(it, task, res, cost_snap)
                cost_rows.append(cost_snap.id)
                profit_rows.append(profit_snap.id)
                rows.append({
                    "item_id": it.id, "asin": it.asin, "title": it.title,
                    "mode": task.mode,
                    "old_cost": old_res["total_cost"], "new_cost": res["total_cost"],
                    "old_margin": old_res["margin"], "new_margin": res["margin"],
                    "margin_delta": (None if old_res["margin"] is None or res["margin"] is None
                                     else round(res["margin"] - old_res["margin"], 4)),
                    "old_passes": old_res["passes_threshold"],
                    "new_passes": res["passes_threshold"],
                    "missing_inputs": res["missing_inputs"],
                    "duty_amount": float(duty["amount"]) if duty and duty.get("amount") is not None else None,
                    "cost_snapshot_id": cost_snap.id,
                    "profit_snapshot_id": profit_snap.id,
                })

            # 11 步：汇总
            below = sum(1 for r in rows if r["new_passes"] is False)
            crossed = sum(1 for r in rows if r["old_passes"] is True and r["new_passes"] is False)
            task.items = rows
            task.scope = {**(task.scope or {}), "resolved": scope_info,
                          "skipped": skipped}
            task.affected_item_count = len(rows)
            task.below_threshold_count = below
            task.param_versions = param_versions
            task.status = "SUCCESS"
            task.finished_at = _now()
            self.db.commit()

            # 12 步：日志与状态同步
            summary = {"items": len(rows), "skipped": len(skipped), "below_threshold": below,
                       "crossed_down": crossed, "applied": applied_count,
                       "mode": task.mode, "scope": scope_info,
                       "snapshots": {"cost": len(cost_rows), "profit": len(profit_rows)}}
            if async_task:
                task_center.add_log(self.db, async_task, f"重算完成：{summary}")
                async_task.result = {"recalc_task_id": task.id, "summary": summary}
            self.db.commit()
            self.db.refresh(task)
            return task
        except Exception as exc:      # 失败也要留痕，并交给 task_center 决定是否重试
            self.db.rollback()
            task = self.db.get(RecalcTask, recalc_task_id)
            task.status = "FAILED"
            task.finished_at = _now()
            task.param_versions = (task.param_versions or []) + [{"error": str(exc)[:500]}]
            self.db.commit()
            logger.exception("recalc task %s failed", recalc_task_id)
            raise

    # ------------------------------------------------------------ 内部步骤
    def _resolve_targets(self, task: RecalcTask) -> tuple[list[SelectionItem], dict]:
        explicit = task.affected_product_ids or []
        if explicit:
            ids = [int(x) for x in explicit]
            q = (self.db.query(SelectionItem)
                 .filter(SelectionItem.org_id == self.org_id, SelectionItem.id.in_(ids)))
            return q.order_by(SelectionItem.id).all(), {"by": "explicit_ids", "count": len(ids)}

        scope = task.scope or {}
        if scope.get("event_type") == "FX_CHANGED":
            # 汇率变动影响所有「以非 CNY 计价、含 CNY 成本」的商品：
            # 这里按「有测算记录」筛选，逐项分币种折算由 compute_cost 完成
            sub = (self.db.query(SelectionCostModel.item_id)
                   .filter(SelectionCostModel.org_id == self.org_id))
            items = (self.db.query(SelectionItem)
                     .filter(SelectionItem.org_id == self.org_id,
                             SelectionItem.id.in_(sub))
                     .order_by(SelectionItem.id).all())
            return items, {"by": "fx_affected_costed_items", "count": len(items),
                           "note": "汇率影响所有有成本测算的商品，按分币种逐项折算"}
        ev = None
        if task.trigger_event_id:
            ev = self.db.get(EnvEvent, task.trigger_event_id)
        if ev is None:
            return [], {"by": "none", "count": 0, "note": "既无显式商品也无事件范围"}

        q = self.db.query(SelectionItem).filter(SelectionItem.org_id == self.org_id)
        markets = [m for m in (ev.apply_markets or []) if m]
        cats = [c for c in (ev.apply_categories or []) if c]
        chans = [c for c in (ev.apply_channels or []) if c in ("FBA", "FBM")]
        if markets:
            q = q.filter(SelectionItem.market.in_(markets))
        if cats:
            from sqlalchemy import or_
            q = q.filter(or_(*[SelectionItem.category.ilike(f"%{c}%") for c in cats]))
        if chans:
            q = q.filter(SelectionItem.fulfillment.in_(chans))
        items = q.order_by(SelectionItem.id).all()
        return items, {"by": "event_scope", "markets": markets, "categories": cats,
                       "channels": chans, "count": len(items),
                       "event_type": scope.get("event_type")}

    def _inputs_from_model(self, model: SelectionCostModel) -> CostInput:
        return CostInput(
            mode=model.mode, selling_price=model.selling_price,
            price_currency=model.price_currency, fx_rate=model.fx_rate,
            unit_cost=model.unit_cost, first_leg=model.first_leg, last_leg=model.last_leg,
            fulfillment_fee=model.fulfillment_fee, storage_share=model.storage_share,
            ad_reserve=model.ad_reserve,
            ad_plan=("NONE" if (model.ad_reserve or 0) == 0 else "RESERVE_10PCT")
            if model.ad_reserve is not None else "UNKNOWN",
            platform_fee_rate=model.platform_fee_rate, threshold=model.threshold,
            contains_test_data=model.contains_test_data,
            test_fields=list(model.test_fields or []),
        )

    def _build_changes(self, task: RecalcTask) -> tuple[dict, list[dict]]:
        """按事件类型取「本次要应用的参数变化」。

        ACTUAL：只认已 APPROVED 的 `cost_parameters`（现行值即基准，变化来自参数版本）。
        FORECAST：用事件里的幅度做假设，并明确标 `UNAPPROVED_ASSUMPTION`。
        """
        pv: list[dict] = []
        changes: dict = {}
        snapshot = (task.scope or {}).get("payload") or {}
        explicit_ids = [i for i in ((task.scope or {}).get("param_ids") or []) if i]
        fx_rate_id = (task.scope or {}).get("fx_rate_id") or \
            ((task.scope or {}).get("event_id") if
             (task.scope or {}).get("event_type") == "FX_CHANGED" else None)
        if (task.scope or {}).get("event_type") == "FX_CHANGED" and fx_rate_id:
            from app.models.d1d7 import ExchangeRateHistory
            from app.services.fx_service import to_param_rate
            rate = self.db.get(ExchangeRateHistory, fx_rate_id)
            if rate is not None:
                param_rate, dir_note = to_param_rate(rate.base_ccy, rate.quote_ccy,
                                                     float(rate.rate))
                if param_rate is not None:
                    pv.append({"param_key": "fx_rate", "value": param_rate,
                               "rate_id": rate.id,
                               "pair": f"{rate.base_ccy}/{rate.quote_ccy}",
                               "quoted_rate": float(rate.rate),
                               "change_rate": float(rate.change_rate or 0),
                               "approval": "RATE_VALID" if task.mode == "ACTUAL"
                               else "UNAPPROVED_ASSUMPTION",
                               "source": f"exchange_rate_history#{rate.id}",
                               "note": dir_note})
                    changes["fx_rate"] = {"value": param_rate,
                                          "source": f"fx_rate#{rate.id}"}
                    changes["_note"] = (f"汇率事件 #{rate.id}（{rate.base_ccy}/{rate.quote_ccy} "
                                        f"{float(rate.rate)}，{dir_note}）")
                    return changes, pv
            changes["_note"] = "汇率记录缺失或不适用于成本模型：按现行参数重建快照"
            return changes, pv
        if explicit_ids and task.mode == "ACTUAL":
            # 参数审批直接驱动的重算：只应用本次审批生效的那几条参数
            params = (self.db.query(CostParameter)
                      .filter(CostParameter.org_id == self.org_id,
                              CostParameter.id.in_(explicit_ids),
                              CostParameter.approval_status == "APPROVED")
                      .order_by(CostParameter.version).all())
            changes["_note"] = (("本次审批生效的参数变更："
                                 + ", ".join(f"{p.param_key}#{p.id}v{p.version}"
                                             for p in params)) if params else
                                "未找到已审批参数（可能已被取代）：按现行基线重建快照")
            for p in params:
                pv.append({"param_key": p.param_key, "param_id": p.id, "version": p.version,
                           "value": p.value, "value_type": p.value_type,
                           "approval": p.approval_status,
                           "scope": {"country": p.country, "market": p.market,
                                     "category": p.category, "channel": p.channel,
                                     "route": p.route, "asin": getattr(p, "asin", None)}})
            changes["_param_objects"] = params
            return changes, pv
        if task.mode == "ACTUAL":
            # 只应用「本事件审批所确认的参数变更」，不把全部现行参数无差别套一遍：
            # 现行参数可能来自其它事件、口径不同（如 first_leg 一个是 CNY/件、
            # 一个是 USD/件），无差别应用会造成 2 倍以上的成本虚高。
            q = (self.db.query(CostParameter)
                 .filter(CostParameter.org_id == self.org_id,
                         CostParameter.is_current.is_(True),
                         CostParameter.approval_status == "APPROVED",
                         CostParameter.value_type == "ACTUAL"))
            linked = q.filter(CostParameter.event_id == task.trigger_event_id).all() \
                if task.trigger_event_id else []
            if not linked and task.trigger_event_id:
                linked = (q.join(ParamChangeRequest,
                                 ParamChangeRequest.result_param_id == CostParameter.id)
                          .filter(ParamChangeRequest.event_id == task.trigger_event_id,
                                  ParamChangeRequest.status == "APPROVED").all())
            params = linked
            # 说明性文字不放 param_versions（那里只放真实参数版本，便于核对），另存 scope
            changes["_note"] = (("本事件已审批的参数变更："
                                 + ", ".join(f"{p.param_key}#{p.id}" for p in params))
                                if params else
                                "本事件未关联任何已审批参数变更：按现行测算基线重建快照，"
                                "不套用无关参数")
            if not params and snapshot.get("param_key"):
                # 事件已审批但参数变更还没批：明确记录「未应用」，不留空白也不假装应用了
                pv.append({"param_key": snapshot["param_key"], "version": None,
                           "value": snapshot.get("change_value"),
                           "assumption_pct": snapshot.get("change_pct"),
                           "approval": "NOT_APPLIED",
                           "note": "事件已审批，但对应参数变更未审批/未关联，本次只重建基线快照"})
            for p in params:
                pv.append({"param_key": p.param_key, "param_id": p.id, "version": p.version,
                           "value": p.value, "value_type": p.value_type,
                           "approval": p.approval_status,
                           "scope": {"country": p.country, "market": p.market,
                                     "category": p.category, "channel": p.channel,
                                     "route": p.route, "asin": getattr(p, "asin", None)}})
            changes["_param_objects"] = params
            return changes, pv

        for key in ("param_key", "change_pct", "change_value"):
            if snapshot.get(key) is not None:
                pv.append({"param_key": snapshot.get("param_key"),
                           "assumption_pct": snapshot.get("change_pct"),
                           "value": snapshot.get("change_value"),
                           "approval": "UNAPPROVED_ASSUMPTION", "mode": "FORECAST"})
                changes[snapshot["param_key"]] = {"pct": snapshot.get("change_pct"),
                                                  "value": snapshot.get("change_value"),
                                                  "source": f"forecast:{task.event_key}"}
        return changes, pv

    def _apply(self, changes: dict, base: CostInput, item: SelectionItem,
               pv: list[dict]) -> tuple[CostInput, int]:
        """同一份「商品 → 参数」匹配规则：范围外不动、缺值不动、每次应用登记版本。"""
        import copy
        if not changes:
            return copy.copy(base), 0
        params = changes.get("_param_objects") or []
        new = copy.copy(base)
        applied = 0
        field_map = {"unit_cost": "unit_cost", "first_leg": "first_leg", "last_leg": "last_leg",
                     "fulfillment_fee": "fulfillment_fee", "storage_share": "storage_share",
                     "fx_rate": "fx_rate", "platform_fee_rate": "platform_fee_rate"}
        for p in params:
            if not self._param_hits_item(p, item):
                continue
            field = field_map.get(p.param_key)
            if field is None or p.value is None or p.value_type != "ACTUAL":
                continue
            # 费用项与履约方式绑定：FBA 的配送/仓储费不适用于 FBM，反之亦然
            mode = (item.fulfillment or "").upper()
            if p.param_key in ("fulfillment_fee", "storage_share") and mode == "FBM":
                continue
            if p.param_key == "last_leg" and mode == "FBA":
                continue
            setattr(new, field, float(p.value))
            applied += 1
        for key, chg in changes.items():
            if key.startswith("_"):
                continue
            field = field_map.get(key)
            cur = getattr(base, field, None) if field else None
            if field and cur is not None:
                if chg.get("value") is not None:
                    setattr(new, field, float(chg["value"]))
                    applied += 1
                elif chg.get("pct") is not None:
                    setattr(new, field, round(float(cur) * (1 + float(chg["pct"])), 6))
                    applied += 1
        return new, applied

    @staticmethod
    def _param_hits_item(p: CostParameter, item: SelectionItem) -> bool:
        """参数范围匹配：ASIN 最优先，其次国家/站点/类目/渠道。空范围 = 全局。"""
        asin = getattr(p, "asin", None)
        if asin:
            return item.asin == asin
        if p.market and item.market != p.market:
            return False
        if p.category and (item.category or "").lower() != p.category.lower():
            return False
        if p.channel and item.fulfillment != p.channel:
            return False
        return True

    def _duty_amount(self, item: SelectionItem, base: CostInput,
                     mode: str) -> dict | None:
        """D2 关税钩子。

        1. 已有该商品该模式的关税计算（人工算过/上次重算算过）→ 直接用，保证同口径；
        2. 没有但有报关档案的 HS 编码 → 现场按生效规则算一次并留痕；
        3. 都没有（缺 HS / 缺申报货值）→ 留空并写明原因，**不按 0**。
        """
        calc = (self.db.query(DutyCalculation)
                .filter(DutyCalculation.item_id == item.id,
                        DutyCalculation.mode == mode)
                .order_by(DutyCalculation.id.desc()).first())
        if calc is None:
            try:
                from app.services.duty_service import DutyService
                duty = DutyService(self.db, self.org_id, self.user_id, self.user_name)
                prof = duty.get_customs_profile(item.id, item.market or "")
                if prof and prof.hs_code:
                    res = duty.calculate(item_id=item.id, mode=mode,
                                         purchase_cost=None,  # 成本口径由 pricing 负责，这里只算税
                                         declared_value=(float(prof.declared_value)
                                                         if prof.declared_value is not None else None))
                    calc_id = res.get("calculation_id")
                    if res["status"] == "OK":
                        return {"amount": res["duty_amount"], "status": res["status"],
                                "calc_id": calc_id, "hs_code": res["hs_code"],
                                "rule_version": res["rule_version"],
                                "currency": res["landed_currency"],
                                "hs_confirmed": bool(prof.hs_confirmed),
                                "why": (None if prof.hs_confirmed
                                        else "HS 尚未经关务确认（hs_confirmed=false），按现档计算并标注")}
                    return {"amount": None, "status": res["status"], "calc_id": calc_id,
                            "hs_code": res["hs_code"], "rule_version": None,
                            "why": res["status_note"]}
                return {"amount": None, "why": "无报关档案（缺 HS），关税项留空，不按 0 处理"}
            except Exception as exc:      # 关税计算失败不能拖垮整次重算
                return {"amount": None, "why": f"关税计算异常：{exc}"}
        return {"amount": calc.duty_amount, "status": calc.status,
                "calc_id": calc.id, "hs_code": calc.hs_code,
                "rule_version": calc.rule_version,
                "currency": calc.landed_currency,
                "why": None if calc.status == "OK" else f"关税计算状态 {calc.status}"}

    def _rd_amortized(self, item: SelectionItem, inputs: "CostInput") -> dict:
        """D6：该商品关联研发项目的一次性成本摊销（CNY/件 → 折算到售价币种）。

        缺月销/缺基数 → 单件摊销为 None（不按 0 摊），并说明原因；
        缺汇率不硬加，避免把 CNY 金额直接加到 USD 成本上。
        """
        try:
            from app.services.rd_service import RdService
            out = RdService(self.db, self.org_id, self.user_id, self.user_name
                            ).unit_cost_for_item(item.id)
        except Exception as exc:      # 摊销失败不应拖垮整次重算
            return {"amount": None, "included_in_total": False,
                    "why": f"读取研发摊销失败：{str(exc)[:200]}"}
        cny = out.get("unit_cost_cny")
        if cny is None:
            return {"amount": None, "included_in_total": False, "currency": "CNY",
                    "project_id": out.get("project_id"), "status": out.get("status"),
                    "why": out.get("note") or "无研发摊销或摊销基数缺失（不按 0 处理）"}
        fx = inputs.fx_rate
        ccy = inputs.price_currency or "CNY"
        if ccy.upper() == "CNY":
            amount = round(float(cny), 6)
            return {"amount": amount, "included_in_total": True, "currency": "CNY",
                    "project_id": out.get("project_id"), "status": "OK",
                    "unit_cost_cny": float(cny), "note": "售价币种为 CNY，直接并入"}
        if not fx:
            return {"amount": float(cny), "included_in_total": False, "currency": "CNY",
                    "project_id": out.get("project_id"), "status": "FX_MISSING",
                    "why": f"摊销为 CNY/件，缺汇率无法折算到 {ccy}，未并入总成本（不猜）"}
        amount = round(float(cny) / float(fx), 6)
        return {"amount": amount, "included_in_total": True, "currency": ccy,
                "project_id": out.get("project_id"), "status": "OK",
                "unit_cost_cny": float(cny), "fx_rate": float(fx),
                "note": f"{float(cny):.4f} CNY ÷ {float(fx)} = {amount:.4f} {ccy}"}

    def _write_cost_snapshot(self, item: SelectionItem, task: RecalcTask,
                             inputs: CostInput, res: dict, duty: dict | None) -> ProductCostSnapshot:
        # 同一 (item, mode) 只保留一条 is_current；FORECAST 不影响 ACTUAL
        (self.db.query(ProductCostSnapshot)
         .filter(ProductCostSnapshot.org_id == self.org_id,
                 ProductCostSnapshot.item_id == item.id,
                 ProductCostSnapshot.mode == task.mode,
                 ProductCostSnapshot.is_current.is_(True))
         .update({"is_current": False}, synchronize_session=False))
        breakdown = dict(res.get("components") or {})
        duty_amount = duty.get("amount") if duty else None
        duty_ccy = duty.get("currency") if duty else None
        base_cost = res.get("total_cost")
        included = False
        if duty_amount is not None and base_cost is not None:
            if duty_ccy and duty_ccy == inputs.price_currency:
                base_cost = round(float(base_cost) + float(duty_amount), 6)
                included = True
        breakdown["duty"] = {**(duty or {}),
                             "included_in_total": included,
                             "note": ("关税已按同币种并入总成本" if included
                                      else ("关税币种与售价币种不同，未并入总成本，"
                                            "需按汇率换算后合并（D7 分币种口径）"
                                            if duty_amount is not None else None))}
        rd = self._rd_amortized(item, inputs)
        rd_cost = None
        if rd.get("amount") is not None and rd.get("included_in_total") and base_cost is not None:
            base_cost = round(float(base_cost) + float(rd["amount"]), 6)
            rd_cost = float(rd["amount"])
        breakdown["rd_amortization"] = {**rd, "merged_amount": rd_cost}
        breakdown["missing_inputs"] = res.get("missing_inputs")
        snap = ProductCostSnapshot(
            org_id=self.org_id, item_id=item.id, asin=item.asin, mode=task.mode,
            currency=inputs.price_currency or "CNY",
            purchase_cost=_dec(inputs.unit_cost), first_leg_cost=_dec(inputs.first_leg),
            last_leg_cost=_dec(inputs.last_leg), fulfillment_cost=_dec(inputs.fulfillment_fee),
            storage_cost=_dec(inputs.storage_share),
            customs_duty=_dec(duty["amount"]) if duty and duty.get("amount") is not None else None,
            clearance_fee=None, other_cost=_dec(inputs.ad_reserve),
            amortized_rd_cost=(_dec(rd_cost) if rd_cost is not None else None),
            total_cost=_dec(base_cost),
            breakdown=breakdown,
            param_versions=task.param_versions,
            duty_calc_id=duty.get("calc_id") if duty else None,
            trigger_type=task.event_type, trigger_id=task.trigger_event_id,
            recalc_task_id=task.id, model_version=MODEL_VERSION,
            is_current=True, snapshot_at=_now(), contains_test_data=item.contains_test_data,
        )
        self.db.add(snap)
        self.db.flush()
        return snap

    def _write_profit_snapshot(self, item: SelectionItem, task: RecalcTask, res: dict,
                               cost_snap: ProductCostSnapshot) -> ProductProfitSnapshot:
        (self.db.query(ProductProfitSnapshot)
         .filter(ProductProfitSnapshot.org_id == self.org_id,
                 ProductProfitSnapshot.item_id == item.id,
                 ProductProfitSnapshot.mode == task.mode,
                 ProductProfitSnapshot.is_current.is_(True))
         .update({"is_current": False}, synchronize_session=False))
        margin = res.get("margin")
        risk = None
        rec = None
        if margin is not None:
            if margin >= 0.35:
                risk, rec = "LOW", "维持当前定价与采购策略"
            elif margin >= 0.20:
                risk, rec = "MEDIUM", "监控成本项，评估调价空间"
            elif margin >= 0:
                risk, rec = "HIGH", "重新议价或调整售价，复核选品资格"
            else:
                risk, rec = "EXTREME", "暂停推广，立即重评选品资格"
        snap = ProductProfitSnapshot(
            org_id=self.org_id, item_id=item.id, asin=item.asin, mode=task.mode,
            scenario="BASELINE" if task.mode == "ACTUAL" else "PESSIMISTIC",
            currency=res.get("price_currency") or "CNY",
            price=_dec(res.get("selling_price")),
            unit_cost=_dec(cost_snap.total_cost), total_cost=_dec(cost_snap.total_cost),
            gross_profit=_dec(res.get("gross_profit")), net_profit=_dec(res.get("net_profit")),
            net_margin=_dec(margin),
            break_even_price=_dec(res.get("break_even_price")),
            risk_level=risk, recommendation=rec,
            cost_snapshot_id=cost_snap.id, trigger_type=task.event_type,
            trigger_id=task.trigger_event_id, recalc_task_id=task.id,
            model_version=MODEL_VERSION, is_current=True, snapshot_at=_now(),
            contains_test_data=item.contains_test_data,
        )
        self.db.add(snap)
        self.db.flush()
        return snap

    # ------------------------------------------------------------ 任务控制
    def pause(self, task_id: int, note: str | None = None) -> RecalcTask:
        task = self._get(task_id)
        if task.status not in ("PENDING", "RUNNING"):
            raise ValueError(f"任务状态 {task.status} 不可暂停")
        task.status = "PAUSED"
        task.paused_at = _now()
        self._log(task, f"人工暂停：{note or '未填原因'}")
        self.db.commit()
        return task

    def cancel(self, task_id: int, note: str | None = None) -> RecalcTask:
        task = self._get(task_id)
        if task.status in ("SUCCESS", "CANCELLED"):
            raise ValueError(f"任务状态 {task.status} 不可取消")
        task.status = "CANCELLED"
        task.finished_at = _now()
        self._log(task, f"人工取消：{note or '未填原因'}")
        self.db.commit()
        return task

    def resume(self, task_id: int, note: str | None = None) -> RecalcTask:
        task = self._get(task_id)
        if task.status != "PAUSED":
            raise ValueError("只有 PAUSED 状态可恢复")
        task.status = "PENDING"
        self._log(task, f"人工恢复：{note or '未填原因'}")
        self.db.commit()
        task_center.run_task_async(task.async_task_id) if task.async_task_id else self.run(task.id)
        return task

    def retry(self, task_id: int, note: str | None = None) -> RecalcTask:
        task = self._get(task_id)
        if task.status not in ("FAILED", "CANCELLED", "PAUSED"):
            raise ValueError(f"任务状态 {task.status} 不可重试")
        task.status = "PENDING"
        task.finished_at = None
        task.error_message = None if hasattr(task, "error_message") else None
        self._log(task, f"人工重跑（第 {task.attempts + 1} 次）：{note or '未填原因'}")
        self.db.commit()
        self.run(task.id)
        return task

    def list_tasks(self, *, event_type: str | None = None, status: str | None = None,
                   mode: str | None = None, limit: int = 50, offset: int = 0) -> tuple[list[RecalcTask], int]:
        q = self.db.query(RecalcTask).filter(RecalcTask.org_id == self.org_id)
        if event_type:
            q = q.filter(RecalcTask.event_type == event_type)
        if status:
            q = q.filter(RecalcTask.status == status)
        if mode:
            q = q.filter(RecalcTask.mode == mode)
        total = q.count()
        rows = q.order_by(RecalcTask.id.desc()).offset(offset).limit(limit).all()
        return rows, total

    def get_task(self, task_id: int) -> RecalcTask:
        return self._get(task_id)

    def snapshots(self, item_id: int, *, mode: str | None = None,
                  limit: int = 20) -> dict:
        """按商品查历史成本/利润快照（回答「成本具体变化多少、用哪版规则」）。"""
        cq = (self.db.query(ProductCostSnapshot)
              .filter(ProductCostSnapshot.org_id == self.org_id,
                      ProductCostSnapshot.item_id == item_id))
        pq = (self.db.query(ProductProfitSnapshot)
              .filter(ProductProfitSnapshot.org_id == self.org_id,
                      ProductProfitSnapshot.item_id == item_id))
        if mode:
            cq, pq = cq.filter(ProductCostSnapshot.mode == mode), pq.filter(ProductProfitSnapshot.mode == mode)
        costs = cq.order_by(ProductCostSnapshot.id.desc()).limit(limit).all()
        profits = pq.order_by(ProductProfitSnapshot.id.desc()).limit(limit).all()
        return {"costs": costs, "profits": profits,
                "counts": {"costs": len(costs), "profits": len(profits)}}

    # ------------------------------------------------------------ 小工具
    def _get(self, task_id: int) -> RecalcTask:
        task = self.db.get(RecalcTask, task_id)
        if task is None or task.org_id != self.org_id:
            raise LookupError(f"重算任务 #{task_id} 不存在")
        return task

    def _log(self, task: RecalcTask, message: str) -> None:
        if task.async_task_id:
            from app.models.task import AsyncTask
            at = self.db.get(AsyncTask, task.async_task_id)
            if at is not None:
                task_center.add_log(self.db, at, message)


# ---------------------------------------------------------------- 异步 handler
@task_center.register_handler(TASK_TYPE)
def _handle_recalc(db: Session, task) -> dict:
    """`task_center` 的处理器：把异步任务映射到引擎。

    失败时抛异常，由 task_center 按 `max_retries` 自动重试并写日志。
    """
    payload = task.payload or {}
    recalc_id = payload.get("recalc_task_id")
    if not recalc_id:
        raise ValueError("异步任务缺少 recalc_task_id")
    engine = RecalcEngine(db, task.org_id, task.created_by, "task_center")
    rt = engine.run(int(recalc_id))
    return {"recalc_task_id": rt.id, "status": rt.status,
            "affected": rt.affected_item_count,
            "below_threshold": rt.below_threshold_count}


def trigger_cost_recalculation(db: Session, org_id: int, event_type: str, event_id: int,
                               affected_product_ids: list[int] | None = None,
                               calculation_mode: str = "ACTUAL", *,
                               reason: str | None = None, force: bool = False,
                               run_async: bool = True, user_id: int | None = None,
                               user_name: str | None = None,
                               param_ids: list[int] | None = None) -> dict:
    """模块级统一入口（提示词第十节要求的函数签名）。"""
    engine = RecalcEngine(db, org_id, user_id, user_name)
    return engine.trigger(event_type, event_id, affected_product_ids, calculation_mode,
                          reason=reason, force=force, run_async=run_async,
                          param_ids=param_ids)


__all__ = ["RecalcEngine", "trigger_cost_recalculation", "event_key", "MODEL_VERSION",
           "TASK_TYPE", "EVENT_TYPE_LABEL", "RECALC_EVENT_TYPES", "RECALC_STATUS"]
