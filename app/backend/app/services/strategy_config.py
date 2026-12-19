"""策略阈值配置（D4 报价偏离 / D7 汇率波动 / D5 情景参数共用）。

为什么不再新建一张表：`strategy_profiles` 已经有
`business_line / version / status / rules(JSON) / reason / changed_by` 与审批流程，
把阈值放它的 `rules["thresholds"]` 里，天然获得「版本 + 原因 + 前后值 + 生效时间」，
符合提示词「阈值不得写死在代码里」又不重复造轮子。

默认值只在**没有任何配置**时使用，并在返回值里标 `bootstrap=True`。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.env_dynamics import StrategyProfile

#: 引导默认值（首次启动 / 单测）。真实取值一律读 strategy_profiles.rules
DEFAULT_THRESHOLDS: dict[str, Any] = {
    "quote": {
        "notice": 0.10,       # 10% 提醒
        "watch": 0.20,        # 20% 重点关注
        "block": 0.40,        # 40% 必须填原因、禁止直接确认
        "by_category": {},    # {"Home & Kitchen": {"block": 0.35}}
        "by_supplier": {},    # {"supplier:12": {"notice": 0.05}}
        "require_reason_from": 0.40,
        "auto_manual_check_when_baseline_missing": True,
    },
    "fx": {
        "alert": 0.01,        # ≤1%：只记录
        "notice": 0.02,       # 1–2%：提示
        "recalc": 0.03,       # 2–3%：成本影响模拟；>3%：触发重算
        "high_risk": 0.05,    # >5%：高风险，需人工复核
        "by_currency": {},    # {"USD/CNY": {"recalc": 0.025}}
    },
    "amortization": {
        "tooling_amortization_months": 12,   # D6 默认摊销月数
    },
}

BUSINESS_LINE = "SELECTION"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _active_profile(db: Session, org_id: int, business_line: str = BUSINESS_LINE):
    return (db.query(StrategyProfile)
            .filter(StrategyProfile.org_id == org_id,
                    StrategyProfile.business_line == business_line,
                    StrategyProfile.status == "ACTIVE")
            .order_by(StrategyProfile.version.desc(), StrategyProfile.id.desc()).first())


def get_thresholds(db: Session, org_id: int, business_line: str = BUSINESS_LINE) -> dict:
    prof = _active_profile(db, org_id, business_line)
    rules = (prof.rules or {}) if prof else {}
    cfg = rules.get("thresholds") or {}
    merged = {k: {**DEFAULT_THRESHOLDS[k], **(cfg.get(k) or {})} for k in DEFAULT_THRESHOLDS}
    return {
        "thresholds": merged,
        "source": ("strategy_profiles#%s v%s" % (prof.id, prof.version)) if prof else "bootstrap_default",
        "bootstrap": prof is None or "thresholds" not in rules,
        "profile_id": prof.id if prof else None,
        "profile_version": prof.version if prof else None,
    }


def set_thresholds(db: Session, org_id: int, section: str, values: dict, *,
                   reason: str, user_id: int | None = None,
                   business_line: str = BUSINESS_LINE) -> dict:
    """改阈值 = 新版本策略 + 记录前后值。旧版本置 SUPERSEDED。"""
    if section not in DEFAULT_THRESHOLDS:
        raise ValueError(f"未知配置段 {section}，可选 {list(DEFAULT_THRESHOLDS)}")
    if not (reason or "").strip():
        raise ValueError("修改阈值必须填写原因（审计要求）")
    for k, v in values.items():
        if k in ("notice", "watch", "block", "alert", "recalc", "high_risk",
                 "require_reason_from") and not (0 <= float(v) <= 5):
            raise ValueError(f"{k} 阈值应在 [0,5] 区间")

    prof = _active_profile(db, org_id, business_line)
    before = get_thresholds(db, org_id, business_line)["thresholds"][section]
    new_rules = dict((prof.rules or {}) if prof else {})
    thresholds = dict(new_rules.get("thresholds") or {})
    thresholds[section] = {**thresholds.get(section, {}), **values}
    new_rules["thresholds"] = thresholds

    version = (prof.version + 1) if prof else 1
    if prof:
        prof.status = "SUPERSEDED"
    row = StrategyProfile(
        org_id=org_id, business_line=business_line,
        name=(prof.name if prof else "默认策略"),
        version=version, status="ACTIVE", rules=new_rules,
        change_note=f"[阈值调整:{section}] {reason}"[:500],
        margin_threshold=(float(prof.margin_threshold) if prof else 0.30),
        weights=(prof.weights if prof else {"demand": 0.30, "competition": 0.25,
                                            "supply": 0.25, "compliance": 0.20}),
        hard_gates=(prof.hard_gates if prof else {"margin": True, "compliance": True,
                                                 "cost_complete": True}),
        approved_by=user_id, approved_by_name=None, approved_at=_now(),
        data_source="TEST",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"profile_id": row.id, "version": row.version,
            "section": section, "before": before,
            "after": get_thresholds(db, org_id, business_line)["thresholds"][section],
            "superseded_profile_id": prof.id if prof else None}


def thresholds_for_quote(db: Session, org_id: int, *, category: str | None = None,
                         supplier_id: int | None = None) -> dict:
    """报价阈值：按类目/供应商可以更严，取最严的一套。"""
    base = get_thresholds(db, org_id)["thresholds"]["quote"]
    out = {k: base[k] for k in ("notice", "watch", "block")}
    applied = ["GLOBAL"]
    if category:
        for key, cfg in (base.get("by_category") or {}).items():
            if key.lower() in (category or "").lower():
                for k in ("notice", "watch", "block"):
                    if cfg.get(k) is not None:
                        out[k] = min(out[k], float(cfg[k]))
                applied.append(f"category:{key}")
    if supplier_id:
        cfg = (base.get("by_supplier") or {}).get(f"supplier:{supplier_id}") \
            or (base.get("by_supplier") or {}).get(str(supplier_id)) or {}
        for k in ("notice", "watch", "block"):
            if cfg.get(k) is not None:
                out[k] = min(out[k], float(cfg[k]))
        if cfg:
            applied.append(f"supplier:{supplier_id}")
    return {**out, "applied": applied, "require_reason_from":
            min(base.get("require_reason_from", 0.40), out["block"])}


def thresholds_for_fx(db: Session, org_id: int, pair: str | None = None) -> dict:
    base = get_thresholds(db, org_id)["thresholds"]["fx"]
    out = {k: float(base[k]) for k in ("alert", "notice", "recalc", "high_risk")}
    applied = ["GLOBAL"]
    if pair:
        cfg = (base.get("by_currency") or {}).get(pair) or {}
        for k in out:
            if cfg.get(k) is not None:
                out[k] = float(cfg[k])
        if cfg:
            applied.append(f"pair:{pair}")
    return {**out, "applied": applied}


def amortization_months(db: Session, org_id: int) -> tuple[int, str]:
    cfg = get_thresholds(db, org_id)["thresholds"]["amortization"]
    months = int(cfg.get("tooling_amortization_months") or 12)
    src = "strategy_config" if not get_thresholds(db, org_id)["bootstrap"] else "bootstrap_default"
    return months, src


__all__ = ["DEFAULT_THRESHOLDS", "get_thresholds", "set_thresholds", "thresholds_for_quote",
           "thresholds_for_fx", "amortization_months", "BUSINESS_LINE"]
