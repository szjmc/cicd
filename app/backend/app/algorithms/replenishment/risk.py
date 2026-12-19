"""风险分级与预计日期（阶段一 §2 输出字段）。"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

from app.algorithms.replenishment.config import RISK_HIGH, RISK_LOW, RISK_MEDIUM


@dataclass
class RiskAssessment:
    level: str
    days_of_cover: float | None
    expected_stockout_date: str | None
    expected_arrival_date: str | None
    reason: str

    def as_dict(self) -> dict:
        return {"risk_level": self.level,
                "days_of_cover": (None if self.days_of_cover is None
                                  else round(self.days_of_cover, 2)),
                "expected_stockout_date": self.expected_stockout_date,
                "expected_arrival_date": self.expected_arrival_date,
                "risk_reason": self.reason}


def assess(position: float, mean_daily: float, lead_time_days: int, review_period_days: int,
           today: date | None = None) -> RiskAssessment:
    """HIGH = 会在交期前断货；MEDIUM = 覆盖不了 L+R；否则为 LOW。"""
    today = today or date.today()
    arrival = today + timedelta(days=max(1, int(lead_time_days)))
    shortage_days = max(1, int(lead_time_days) + int(review_period_days))
    if mean_daily <= 0:
        return RiskAssessment(RISK_LOW, None, None, arrival.isoformat(),
                              "无需求（日均 ≤ 0），不构成缺货风险")
    cover = max(0.0, float(position)) / float(mean_daily)
    stockout = today + timedelta(days=int(math.floor(cover)))
    if cover < lead_time_days:
        level = RISK_HIGH
        reason = (f"可用库存仅够 {cover:.1f} 天，采购提前期 {lead_time_days} 天，"
                  f"预计 {stockout.isoformat()} 断货")
    elif cover < shortage_days:
        level = RISK_MEDIUM
        reason = (f"可用库存可支撑 {cover:.1f} 天，覆盖不足保护期 {shortage_days} 天")
    else:
        level = RISK_LOW
        reason = f"可用库存可支撑 {cover:.1f} 天，覆盖保护期 {shortage_days} 天"
    return RiskAssessment(level, cover, stockout.isoformat(), arrival.isoformat(), reason)


def rank_risk(level: str) -> int:
    return {RISK_HIGH: 3, RISK_MEDIUM: 2, RISK_LOW: 1}.get(level, 0)


def risk_summary(items: list[dict]) -> dict:
    counts = {RISK_HIGH: 0, RISK_MEDIUM: 0, RISK_LOW: 0}
    for item in items:
        level = item.get("risk_level")
        if level in counts:
            counts[level] += 1
    total_amount = round(sum(float(i.get("suggested_amount") or 0) for i in items), 2)
    return {"counts": counts, "total_items": len(items), "total_amount": total_amount,
            "highest": (RISK_HIGH if counts[RISK_HIGH] else
                        RISK_MEDIUM if counts[RISK_MEDIUM] else RISK_LOW)}
