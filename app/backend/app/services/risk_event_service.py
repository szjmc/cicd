"""D1 风险事件状态机与审批（事实状态 / 审批状态两套独立）。

状态机（`event_state`，**结论**）：

```
                 ┌────────────── PENDING_VERIFICATION ───────────┐
                 │  (缺生效时间/无范围/来源冲突/要素不全/低等级高影响) │
                 ▼                                                │
  新事件 ──► ACTUAL(事实，待审批) ──► EXPIRED(过了有效期)           │
                 │                                                │
                 ├──► FORECAST(预测，只能进模拟)                     │
                 └──► REJECTED(被否决) ◄───────────────────────────┘
```

审批状态（`event_approval_status`，**授权**）：`PENDING_APPROVAL → APPROVED / REJECTED`，
已批准的还可 `REVOKED`（撤销后事件回 PENDING_VERIFICATION）。

两条铁律：

1. `ACTUAL` **不等于** `APPROVED`：事实成立只说「这话是真的」，能不能进正式成本要另批；
2. 审批人**不能**是提交人（`is_self_approval` 会记录，且默认直接拒绝）。
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from app.agents.product_selection import policy_agent as PA
from app.models.d1d7 import (EVENT_APPROVAL_STATES, EVENT_STATES,
                             EnvEventApproval, EnvEventSource, EnvEventVersion)
from app.models.env_dynamics import EnvEvent, EnvSource
from app.services import credibility_service


def _now() -> datetime:
    return datetime.now(timezone.utc)


class RiskEventError(ValueError):
    """状态机非法迁移 / 校验失败。"""


class RiskEventService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None,
                 user_name: str | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.user_name = user_name

    # ------------------------------------------------------------ 查询
    def _get(self, event_id: int) -> EnvEvent:
        ev = self.db.get(EnvEvent, event_id)
        if ev is None or ev.org_id != self.org_id:
            raise LookupError(f"事件 #{event_id} 不存在")
        return ev

    def sources_of(self, event_id: int) -> list[EnvEventSource]:
        return (self.db.query(EnvEventSource)
                .filter(EnvEventSource.event_id == event_id)
                .order_by(EnvEventSource.id).all())

    def approvals_of(self, event_id: int) -> list[EnvEventApproval]:
        return (self.db.query(EnvEventApproval)
                .filter(EnvEventApproval.event_id == event_id)
                .order_by(EnvEventApproval.id).all())

    def versions_of(self, event_id: int) -> list[EnvEventVersion]:
        return (self.db.query(EnvEventVersion)
                .filter(EnvEventVersion.event_id == event_id)
                .order_by(EnvEventVersion.version.desc()).all())

    # ------------------------------------------------------------ 证据与分级
    def add_source(self, event_id: int, *, source_id: int | None = None, url: str | None = None,
                   quote: str | None = None, role: str = "CORROBORATING",
                   independent: bool = True, published_at=None) -> EnvEventSource:
        ev = self._get(event_id)
        tier = None
        src = self.db.get(EnvSource, source_id) if source_id else None
        if src is not None:
            tier, _ = PA.source_tier(src.source_type, src.publisher, src.is_official)
        row = EnvEventSource(org_id=self.org_id, event_id=ev.id, source_id=source_id,
                             role=role, source_tier=tier or ev.source_tier,
                             independent=independent, quote=quote, url=url,
                             published_at=published_at, fetched_at=_now())
        self.db.add(row)
        self.db.flush()
        self._recompute_cross_verification(ev)
        self.db.commit()
        self.db.refresh(row)
        return row

    def _recompute_cross_verification(self, ev: EnvEvent) -> None:
        """交叉验证只数**独立**来源，且要求至少两个不同来源实体。"""
        rows = self.sources_of(ev.id)
        indep = [r for r in rows if r.independent and (r.source_id or r.url)]
        distinct = {(r.source_id, (r.url or "")[:60]) for r in indep}
        # 事件自身的主来源也算一个（env_events.source_id / 公告链接）
        primary_url = ((ev.policy_json or {}).get("source_url") or "")[:60]
        if ev.source_id or primary_url:
            distinct.add((ev.source_id, primary_url))
        ev.cross_verified = len(distinct) >= 2
        ev.second_source_ok = ev.cross_verified
        ev.cross_check_note = (
            f"独立来源 {len(distinct)} 个："
            + "、".join(f"{r.role}:{r.source_tier or '?'}" for r in rows[:5])
            if rows else "尚无来源登记")
        # 交叉验证变了，可信度要重算（历史值仍留在版本里）
        if ev.credibility_breakdown:
            self._recompute_credibility(ev)

    def _recompute_credibility(self, ev: EnvEvent) -> None:
        fields = ev.policy_json or {}
        score, breakdown = PA.credibility_6d(
            tier=ev.source_tier or "S4", cross_verified=bool(ev.cross_verified),
            policy_fields=fields)
        ev.credibility = score
        ev.credibility_breakdown = breakdown
        ev.credibility_basis = "；".join(
            f"{k}={v:.2f}" for k, v in breakdown["dims"].items())

    # ------------------------------------------------------------ 提交与判定
    def submit(self, event_id: int, *, policy_fields: dict | None = None,
               source_conflict: bool = False, item_matched: bool | None = None,
               versions_note: str = "") -> dict:
        """把抽取结果判定为事实状态，并进入待审批。

        判定顺序（与提示词 D1 一致）：
        1. 来源分级 → 等级上限状态；
        2. 六种「必须待核实」情形 → PENDING_VERIFICATION（一票否决）；
        3. 官方真实性 + 商品适用性分别记录；
        4. 事实类且过核实 → ACTUAL + PENDING_APPROVAL；预测类 → FORECAST。
        """
        ev = self._get(event_id)
        src = self.db.get(EnvSource, ev.source_id) if ev.source_id else None
        tier = ev.source_tier
        tier_basis = "沿用事件已登记等级"
        if not tier:
            tier, tier_basis = PA.source_tier(
                src.source_type if src else None, src.publisher if src else None,
                bool(src.is_official) if src else False, ev.object_name)
        if policy_fields:
            ev.policy_json = policy_fields
        fields = ev.policy_json or {}
        # 公告里的适用范围同步到事件的 apply_* 字段：重算按此筛商品，避免全库命中
        if fields.get("scope_countries"):
            ev.apply_countries = fields["scope_countries"]
            ev.apply_markets = fields["scope_countries"]
        if fields.get("scope_categories"):
            ev.apply_categories = fields["scope_categories"]
        if fields.get("scope_regions"):
            ev.apply_routes = fields["scope_regions"]
        # 来源自带的可信度先验：作为「历史偏差」维度的替代输入
        score, breakdown = PA.credibility_6d(
            tier=tier, cross_verified=bool(ev.cross_verified), policy_fields=fields,
            source_history_score=(float(src.credibility) if src and src.credibility is not None
                                  else None))
        ev.source_tier = tier
        ev.credibility = score
        ev.credibility_breakdown = breakdown
        ev.credibility_basis = f"{tier_basis}；六维加权 {score:.2f}"

        impact = (ev.impact_level or "").upper() or None
        gaps = PA.verification_gaps(tier=tier, policy_fields=fields,
                                    claim_type=ev.claim_type, impact_level=impact,
                                    source_conflict=source_conflict,
                                    item_matched=item_matched)
        ev.verification_gaps = gaps or None
        auth = PA.official_authenticity(tier=tier, policy_fields=fields,
                                        cross_verified=bool(ev.cross_verified))
        ev.policy_json = {**fields, "authenticity": auth}

        if gaps:
            new_state = "PENDING_VERIFICATION"
        elif ev.claim_type != "FACT":
            new_state = "FORECAST"
        else:
            # 等级上限：S3 及以下不允许进 ACTUAL
            cap_state = PA.TIER_MAX_STATE.get(tier, "PENDING_VERIFICATION")
            new_state = "ACTUAL" if cap_state == "ACTUAL" else (
                "FORECAST" if cap_state == "FORECAST" else "PENDING_VERIFICATION")

        old_state, old_approval = ev.event_state, ev.event_approval_status
        ev.event_state = new_state
        # 只要进入 ACTUAL，就必须走审批；历史审批状态不复用
        if new_state == "ACTUAL":
            ev.event_approval_status = "PENDING_APPROVAL"
        elif new_state in ("FORECAST", "PENDING_VERIFICATION"):
            ev.event_approval_status = None
        ev.state_changed_at = _now()
        ev.data_source = ev.data_source or "TEST"
        self.db.flush()
        self._snapshot_version(ev, reason=versions_note or f"提交判定为 {new_state}")
        self._log_approval(ev, "SUBMIT", old_state, new_state, old_approval,
                           ev.event_approval_status, "提交事件进入判定")
        self.db.commit()
        self.db.refresh(ev)
        return {"event": ev, "tier": tier, "credibility": score, "state": new_state,
                "gaps": gaps, "authenticity": auth,
                "approval_status": ev.event_approval_status,
                "note": ("已进入 ACTUAL 待审批；可信度不等于审批通过" if new_state == "ACTUAL"
                         else "未进入正式成本层")}

    # ------------------------------------------------------------ 审批
    def approve(self, event_id: int, *, reason: str, actor_id: int | None = None,
                actor_role: str | None = None, allow_self: bool = False) -> dict:
        ev = self._get(event_id)
        actor_id = actor_id or self.user_id
        if not (reason or "").strip():
            raise RiskEventError("审批必须填写理由（审计要求）")
        if ev.event_state != "ACTUAL":
            raise RiskEventError(f"事实状态为 {ev.event_state}，只有 ACTUAL 事件可审批")
        if ev.event_approval_status != "PENDING_APPROVAL":
            raise RiskEventError(f"审批状态为 {ev.event_approval_status}，不能重复审批")
        # 「提交人」以最近一次 SUBMIT 流水的操作人为准（事件创建人可能只是原始上传者）
        last_submit = (self.db.query(EnvEventApproval)
                       .filter(EnvEventApproval.event_id == ev.id,
                               EnvEventApproval.action == "SUBMIT")
                       .order_by(EnvEventApproval.id.desc()).first())
        submitted_by = (last_submit.actor_id if last_submit and last_submit.actor_id
                        else ev.created_by)
        if submitted_by and actor_id and submitted_by == actor_id and not allow_self:
            self._log_approval(ev, "APPROVE", ev.event_state, ev.event_state,
                               ev.event_approval_status, ev.event_approval_status,
                               f"自审被拒绝：提交人 {submitted_by} 与审批人相同",
                               actor_id=actor_id, actor_role=actor_role,
                               submitted_by=submitted_by, approved=False,
                               self_approval=True)
            self.db.commit()
            raise RiskEventError("提交人不得审批自己提交的事件（需换人审批）")

        ev.event_approval_status = "APPROVED"
        ev.approved_by = actor_id
        ev.approved_at = _now()
        ev.state_changed_at = _now()
        self.db.flush()
        self._snapshot_version(ev, reason=f"审批通过：{reason}")
        self._log_approval(ev, "APPROVE", ev.event_state, ev.event_state,
                           "PENDING_APPROVAL", "APPROVED", reason,
                           actor_id=actor_id, actor_role=actor_role,
                           submitted_by=submitted_by)
        self.db.commit()
        self.db.refresh(ev)
        return {"event": ev, "approval_status": ev.event_approval_status,
                "approved_by": actor_id}

    def reject(self, event_id: int, *, reason: str, actor_id: int | None = None,
               actor_role: str | None = None, reject_claim: bool = False) -> dict:
        ev = self._get(event_id)
        if not (reason or "").strip():
            raise RiskEventError("驳回必须填写理由")
        if ev.event_approval_status not in ("PENDING_APPROVAL", None):
            raise RiskEventError(f"审批状态为 {ev.event_approval_status}，不可驳回")
        old_state, old_approval = ev.event_state, ev.event_approval_status
        ev.event_approval_status = "REJECTED"
        if reject_claim:
            ev.event_state = "REJECTED"
        ev.state_changed_at = _now()
        self.db.flush()
        self._snapshot_version(ev, reason=f"驳回：{reason}")
        self._log_approval(ev, "REJECT", old_state, ev.event_state, old_approval,
                           "REJECTED", reason, actor_id=actor_id, actor_role=actor_role,
                           submitted_by=ev.created_by)
        self.db.commit()
        self.db.refresh(ev)
        return {"event": ev, "approval_status": "REJECTED", "event_state": ev.event_state}

    def revoke(self, event_id: int, *, reason: str, actor_id: int | None = None,
               actor_role: str | None = None) -> dict:
        """撤销已生效的审批：事件回 PENDING_VERIFICATION，已产生的成本需重算冲回。"""
        ev = self._get(event_id)
        if ev.event_approval_status != "APPROVED":
            raise RiskEventError(f"审批状态为 {ev.event_approval_status}，只有已批准的可撤销")
        if not (reason or "").strip():
            raise RiskEventError("撤销必须填写理由")
        old_state = ev.event_state
        ev.event_approval_status = "REVOKED"
        ev.event_state = "PENDING_VERIFICATION"
        ev.state_changed_at = _now()
        self.db.flush()
        self._snapshot_version(ev, reason=f"撤销审批：{reason}")
        self._log_approval(ev, "REVOKE", old_state, ev.event_state, "APPROVED", "REVOKED",
                           reason, actor_id=actor_id, actor_role=actor_role,
                           submitted_by=ev.created_by)
        self.db.commit()
        self.db.refresh(ev)
        return {"event": ev, "event_state": ev.event_state,
                "approval_status": ev.event_approval_status,
                "follow_up": "该事件驱动的正式成本需按新状态重算（trigger_cost_recalculation）"}

    def expire(self, event_id: int, *, reason: str = "超过有效期") -> dict:
        ev = self._get(event_id)
        if ev.event_state == "EXPIRED":
            return {"event": ev, "event_state": ev.event_state, "note": "已过期"}
        old = ev.event_state
        ev.event_state = "EXPIRED"
        ev.state_changed_at = _now()
        self.db.flush()
        self._snapshot_version(ev, reason=f"失效：{reason}")
        self._log_approval(ev, "EXPIRE", old, "EXPIRED", ev.event_approval_status,
                           ev.event_approval_status, reason)
        self.db.commit()
        return {"event": ev, "event_state": ev.event_state}

    def sweep_expired(self, today: date | None = None) -> list[int]:
        """把过了 `effective_to` 的 ACTUAL 事件置 EXPIRED（供定时任务调用）。"""
        today = today or date.today()
        rows = (self.db.query(EnvEvent)
                .filter(EnvEvent.org_id == self.org_id,
                        EnvEvent.event_state == "ACTUAL",
                        EnvEvent.effective_to.isnot(None),
                        EnvEvent.effective_to < today).all())
        ids = []
        for ev in rows:
            self.expire(ev.id, reason=f"有效期止于 {ev.effective_to}")
            ids.append(ev.id)
        return ids

    # ------------------------------------------------------------ 商品适用性
    def check_applicability(self, event_id: int, item) -> dict:
        """对具体商品判定「这条事件是否适用于它」——与官方真实性无关。"""
        ev = self._get(event_id)
        fields = ev.policy_json or {}
        res = PA.applicability(
            event_scope_countries=fields.get("scope_countries") or ev.apply_countries,
            item_country=getattr(item, "market", None),
            event_categories=fields.get("scope_categories") or ev.apply_categories,
            item_category=getattr(item, "category", None),
            event_hs=fields.get("hs_code"),
            item_hs=getattr(item, "hs_code", None),
        )
        ev.applicable_ok = res["applicable"]
        ev.applicable_note = "；".join(res["reasons"]) or "全部条件命中"
        self.db.commit()
        return {**res, "event_id": event_id,
                "item": {"id": getattr(item, "id", None), "asin": getattr(item, "asin", None),
                         "market": getattr(item, "market", None),
                         "category": getattr(item, "category", None)}}

    # ------------------------------------------------------------ 私有
    def _snapshot_version(self, ev: EnvEvent, reason: str) -> EnvEventVersion:
        n = (self.db.query(EnvEventVersion)
             .filter(EnvEventVersion.event_id == ev.id).count()) + 1
        snap = {c.name: (str(getattr(ev, c.name)) if isinstance(getattr(ev, c.name), (date, datetime))
                         else getattr(ev, c.name))
                for c in EnvEvent.__table__.columns
                if c.name in ("event_type", "object_name", "change_pct", "event_state",
                              "event_approval_status", "source_tier", "credibility",
                              "claim_type", "effective_from", "effective_to",
                              "apply_countries", "apply_categories", "policy_json")}
        row = EnvEventVersion(org_id=self.org_id, event_id=ev.id, version=n,
                              snapshot=snap, change_reason=reason[:500],
                              contains_test_data=ev.contains_test_data)
        self.db.add(row)
        ev.version = n
        return row

    def _log_approval(self, ev: EnvEvent, action: str, from_state, to_state,
                      from_approval, to_approval, reason: str, *,
                      actor_id: int | None = None, actor_role: str | None = None,
                      submitted_by: int | None = None, approved: bool = True,
                      self_approval: bool | None = None) -> EnvEventApproval:
        actor = actor_id or self.user_id
        row = EnvEventApproval(
            org_id=self.org_id, event_id=ev.id, action=action,
            from_state=from_state, to_state=to_state,
            from_approval_status=from_approval, to_approval_status=to_approval,
            actor_id=actor, actor_role=actor_role,
            reason=reason[:1000], decided_at=_now(), submitted_by=submitted_by,
            is_self_approval=(bool(self_approval) if self_approval is not None
                              else bool(submitted_by and actor and submitted_by == actor
                                        and action == "APPROVE" and approved)),
        )
        self.db.add(row)
        return row

    # ------------------------------------------------------------ 阈值联动
    def evaluate_against_config(self, event_id: int) -> dict:
        ev = self._get(event_id)
        return credibility_service.evaluate(self.db, self.org_id, ev)


__all__ = ["RiskEventService", "RiskEventError", "EVENT_STATES", "EVENT_APPROVAL_STATES"]
