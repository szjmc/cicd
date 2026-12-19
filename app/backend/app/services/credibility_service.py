"""D3 可信度闸门配置中心（阈值外置 + 版本 + 审计）。

阶段 1 审查的证据：阈值原本是 `cost_parameter_service.py:55` 的模块常量
`CREDIBILITY_GATE = 0.60`，改一次要发版，且无法按事件类别区分。本模块把阈值
搬进 `credibility_rules` 表：

- **三级作用域**：`GLOBAL`（全局默认）< `SOURCE_TIER`（按来源等级）< `EVENT_TYPE`（按事件类别）
- **冲突取严**：多条规则同时命中时取**最大阈值**（更严格者生效），并在
  `applied_rules` 里列出每条命中规则及其 id/version，便于回答「这次用的哪条规则」
- **版本与审计**：每次修改生成新行（version+1），旧行置 `SUPERSEDED` +
  `superseded_by`；`reason` 与 `changed_by` 必填
- **不回溯**：改阈值**不会**重算历史事件的 `credibility` / `event_state` /
  审批结果 —— 事件表里存的是当时算出的分数，`resolve_gate()` 只影响「从现在起」
  的新判定。`assert_no_retroactive_change()` 用可测的方式把这条约束固化下来。

`DEFAULT_GATE = 0.60` 只在**规则表完全为空**时作为引导默认值使用，
并在返回值里标 `bootstrap=True`，不会静默冒充「已配置」。
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.d1d7 import CredibilityRule
from app.models.env_dynamics import EnvEvent

#: 引导默认值：仅当 rules 表为空时使用（首次启动 / 单测）。不是「配置所在」。
DEFAULT_GATE = 0.60

#: 事件类型 → 规则 scope_key（提示词给的示例口径）
EVENT_TYPE_ALIAS = {
    "TARIFF": "tariff_policy",
    "LOGISTICS_RATE": "logistics_disruption",
    "TRANSIT_TIME": "logistics_disruption",
    "RAW_MATERIAL": "raw_material_price",
    "FX": "exchange_rate",
    "SUPPLIER_PRICE": "supplier_quote",
    "PLATFORM_FEE": "platform_fee",
    "COMPETITION": "competition",
}

#: 首次初始化写入的默认规则（可在界面改，改完以库为准）
DEFAULT_RULES = [
    ("GLOBAL", None, 0.60, "全局默认闸门"),
    ("EVENT_TYPE", "tariff_policy", 0.85, "关税政策影响面大、误判代价高"),
    ("EVENT_TYPE", "logistics_disruption", 0.70, "物流中断/涨价"),
    ("EVENT_TYPE", "raw_material_price", 0.65, "原材料价格"),
    ("EVENT_TYPE", "exchange_rate", 0.60, "汇率波动"),
    ("EVENT_TYPE", "supplier_quote", 0.70, "供应商报价"),
    ("EVENT_TYPE", "platform_fee", 0.60, "平台费率"),
]

TOL = 1e-9


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _norm_key(event_type: str | None) -> str | None:
    if not event_type:
        return None
    return EVENT_TYPE_ALIAS.get(event_type, event_type)


def _active_rules(db: Session, org_id: int, at: datetime | None = None) -> list[CredibilityRule]:
    at = at or _now()
    rows = (db.query(CredibilityRule)
            .filter(CredibilityRule.org_id == org_id, CredibilityRule.status == "ACTIVE")
            .order_by(CredibilityRule.id.asc()).all())
    out = []
    for r in rows:
        eff = r.effective_from
        if eff is not None and eff.tzinfo is None:
            eff = eff.replace(tzinfo=timezone.utc)
        if eff is None or eff <= at:      # 未生效的规则不参与判定
            out.append(r)
    return out


def resolve_gate(db: Session, org_id: int, event_type: str | None = None,
                 source_tier: str | None = None,
                 at: datetime | None = None) -> dict:
    """解析当前生效的闸门。

    返回：
        gate                    最终阈值（多条命中取最大）
        applied_rules           命中的规则 [{id, scope, scope_key, gate, version}]
        second_source_required  是否有规则要求第二独立来源
        bootstrap               True 表示表里没有任何规则，用了引导默认值
    """
    rules = _active_rules(db, org_id, at)
    if not rules:
        return {"gate": DEFAULT_GATE, "applied_rules": [], "second_source_required": False,
                "bootstrap": True, "notice_level": None}

    key = _norm_key(event_type)
    applied: list[CredibilityRule] = []
    for r in rules:
        if r.scope == "GLOBAL":
            applied.append(r)
        elif r.scope == "EVENT_TYPE" and key and r.scope_key in (key, event_type):
            applied.append(r)
        elif r.scope == "SOURCE_TIER" and source_tier and r.scope_key == source_tier:
            applied.append(r)

    if not applied:   # 表里有规则但没有 GLOBAL 兜底
        return {"gate": DEFAULT_GATE, "applied_rules": [], "second_source_required": False,
                "bootstrap": False, "notice_level": None, "no_global_fallback": True}

    gate = max(float(r.gate) for r in applied)
    notice = None
    notices = [float(r.notice_level) for r in applied if r.notice_level is not None]
    if notices:
        notice = min(notices)
    return {
        "gate": round(gate, 4),
        "applied_rules": [
            {"id": r.id, "scope": r.scope, "scope_key": r.scope_key,
             "gate": float(r.gate), "version": r.version} for r in applied
        ],
        "second_source_required": any(r.second_source_required for r in applied),
        "notice_level": notice,
        "bootstrap": False,
    }


def gate_for(db: Session, org_id: int, event_type: str | None = None,
             source_tier: str | None = None) -> float:
    """只要阈值数字时的便捷入口（服务层替换硬编码常量用这个）。"""
    return resolve_gate(db, org_id, event_type, source_tier)["gate"]


def list_rules(db: Session, org_id: int, include_superseded: bool = False) -> list[CredibilityRule]:
    q = db.query(CredibilityRule).filter(CredibilityRule.org_id == org_id)
    if not include_superseded:
        q = q.filter(CredibilityRule.status == "ACTIVE")
    return q.order_by(CredibilityRule.scope.asc(), CredibilityRule.scope_key.asc(),
                      CredibilityRule.version.desc()).all()


def upsert_rule(db: Session, org_id: int, scope: str, scope_key: str | None, gate: float, *,
                reason: str, user_id: int | None = None,
                second_source_required: bool | None = None,
                notice_level: float | None = None,
                effective_from: datetime | None = None) -> CredibilityRule:
    """新增/修改一条阈值规则：旧的置 SUPERSEDED，新的 version+1。"""
    if scope not in ("GLOBAL", "EVENT_TYPE", "SOURCE_TIER"):
        raise ValueError("scope 只能是 GLOBAL / EVENT_TYPE / SOURCE_TIER")
    if scope != "GLOBAL" and not (scope_key or "").strip():
        raise ValueError(f"scope={scope} 必须指定 scope_key")
    if scope == "GLOBAL":
        scope_key = None
    if not (0.0 < float(gate) <= 1.0):
        raise ValueError("阈值必须在 (0, 1] 区间")
    if not (reason or "").strip():
        raise ValueError("修改阈值必须填写原因（审计要求）")

    prev = (db.query(CredibilityRule)
            .filter(CredibilityRule.org_id == org_id, CredibilityRule.scope == scope,
                    CredibilityRule.scope_key == scope_key,
                    CredibilityRule.status == "ACTIVE").first())
    version = (prev.version + 1) if prev else 1
    rule = CredibilityRule(
        org_id=org_id, scope=scope, scope_key=scope_key, gate=gate,
        notice_level=notice_level if notice_level is not None else (prev.notice_level if prev else None),
        second_source_required=(second_source_required if second_source_required is not None
                                else (prev.second_source_required if prev else False)),
        effective_from=effective_from or _now(), version=version, reason=reason,
        status="ACTIVE", changed_by=user_id,
        contains_test_data=True,
    )
    db.add(rule)
    db.flush()
    if prev:
        prev.status = "SUPERSEDED"
        prev.superseded_by = rule.id
        prev.updated_by = user_id
    db.commit()
    db.refresh(rule)
    return rule


def ensure_defaults(db: Session, org_id: int) -> int:
    """幂等写入默认规则（已有任一 GLOBAL 规则则什么都不做）。"""
    existing = (db.query(CredibilityRule)
                .filter(CredibilityRule.org_id == org_id,
                        CredibilityRule.status == "ACTIVE").count())
    if existing:
        return 0
    created = 0
    for scope, key, gate, reason in DEFAULT_RULES:
        db.add(CredibilityRule(org_id=org_id, scope=scope, scope_key=key, gate=gate,
                               reason=reason, version=1, status="ACTIVE",
                               approval_required=True, contains_test_data=True))
        created += 1
    db.commit()
    return created


def history(db: Session, org_id: int, scope: str, scope_key: str | None) -> list[CredibilityRule]:
    return (db.query(CredibilityRule)
            .filter(CredibilityRule.org_id == org_id, CredibilityRule.scope == scope,
                    CredibilityRule.scope_key == scope_key)
            .order_by(CredibilityRule.version.desc()).all())


# ---------------------------------------------------------------- 与事件/参数联动
def evaluate(db: Session, org_id: int, event: EnvEvent) -> dict:
    """判定一条事件能否进正式成本层。

    与 `CostParameterService.decide_value_type` 同口径，但阈值来自配置：
    - 可信度：`event.credibility`（历史值，永不因改配置而变）
    - 闸门：本次解析出的 `gate`
    - **可信度再高也必须人工审批**：本函数只决定 `value_type`，
      `approval_required` 恒为 True，审批在 `CostParameterService.approve` 里发生
    """
    cfg = resolve_gate(db, org_id, getattr(event, "event_type", None),
                       getattr(event, "source_tier", None))
    cred = float(event.credibility) if event.credibility is not None else None
    reasons: list[str] = []
    if getattr(event, "event_state", None) == "ACTUAL" or event.claim_type == "FACT":
        pass
    else:
        reasons.append(f"事实状态为 {getattr(event, 'event_state', None) or event.claim_type}（非 ACTUAL）")
    if not event.cross_verified:
        reasons.append("未通过交叉验证")
    if cred is None:
        reasons.append("可信度缺失（未知不猜）")
    elif cred < cfg["gate"] - TOL:
        reasons.append(f"可信度 {cred:.2f} < 闸门 {cfg['gate']:.2f}"
                       f"（规则 {', '.join(str(r['scope_key'] or r['scope']) for r in cfg['applied_rules'])}）")
    # 未落库的对象该字段可能是 None —— None 与 False 同义：未满足
    if not getattr(event, "second_source_ok", False) and cfg["second_source_required"]:
        reasons.append("该类别要求第二独立来源，尚未满足")

    value_type = "ACTUAL" if not reasons else "FORECAST"
    return {
        "gate": cfg["gate"],
        "credibility": cred,
        "value_type": value_type,
        "blocked_reasons": reasons,
        "applied_rules": cfg["applied_rules"],
        "second_source_required": cfg["second_source_required"],
        "bootstrap": cfg["bootstrap"],
        # 可信度不是审批的替代品
        "approval_required": True,
        "note": ("可信度过闸仅代表可以进入 ACTUAL 待审批层；正式生效仍需人工审批"
                 if value_type == "ACTUAL" else "未过闸，只能写入 FORECAST 旁路参数"),
    }


def assert_no_retroactive_change(db: Session, event_id: int, snapshot: dict) -> None:
    """修改阈值后，历史事件的分数/状态必须与快照完全一致。

    供测试与审计脚本调用：把事件当前的 `credibility / event_state /
    event_approval_status` 与快照比对，不一致即抛错。
    """
    ev = db.get(EnvEvent, event_id)
    if ev is None:
        raise LookupError(f"事件 {event_id} 不存在")
    for field, old in snapshot.items():
        cur = getattr(ev, field, None)
        if isinstance(old, float) or isinstance(cur, float):
            if (cur is None) != (old is None) or (
                    cur is not None and abs(float(cur) - float(old)) > 1e-9):
                raise AssertionError(f"历史字段 {field} 被改写：{old} → {cur}")
        elif cur != old:
            raise AssertionError(f"历史字段 {field} 被改写：{old} → {cur}")


__all__ = ["DEFAULT_GATE", "EVENT_TYPE_ALIAS", "DEFAULT_RULES", "resolve_gate", "gate_for",
           "list_rules", "upsert_rule", "ensure_defaults", "history", "evaluate",
           "assert_no_retroactive_change"]
