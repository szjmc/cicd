"""D7 汇率：历史留痕 / 波动分级 / 分币种重算 —— 服务层。

口径与规则（对应提示词 D7）：

1. **方向固定**：`base_ccy="USD", quote_ccy="CNY", rate=7.20` 读作 **1 USD = 7.20 CNY**。
   写入时若与上一笔比值 > 100 或 < 0.01（方向颠倒），判 `SUSPECT` 并不参与任何计算。
2. **记录字段齐全**：基准币种、目标币种、汇率值、来源（`MANUAL|SCRIPT_IMPORT|API_PROVIDER`）、
   采集时间、生效时间、类型（`SPOT|CENTRAL_PARITY|MONTHLY_AVERAGE|CONTRACT`）、状态
   （`VALID|STALE|SUSPECT|REJECTED`）、上一笔值与变化幅度、原始报文。
3. **波动分级**（阈值来自 `strategy_config`，可按币种对覆盖）：
   `≤1%` 只记录 / `1–2%` 提示 / `2–3%` 成本影响模拟 / `>3%` 触发重算 / `>5%` 人工复核。
4. **异常过滤与去重**：单笔变化 > 15% 视为可疑报价（`SUSPECT`，需人工确认）；
   同一来源在去重窗口内重复上报同一汇率只保留一条（`dedupe=True` 返回原记录）。
5. **有效性检查**：超过 `max_age_hours` 的汇率读出来标 `STALE`，不静默当作最新；
   `convert()` 缺汇率返回 `None`（不猜、不按 1 处理）。
6. **分币种重算**：采购/物流/仓储/平台/供应商报价各按**自己的币种**分别折算，
   **禁止把总成本乘一个汇率**；`impact()` 同时给出 `split` 与 `blanket` 两种口径并标明差异。
7. **重算走统一引擎**：`FX_CHANGED` 事件 + 汇率行 id 作为事件 id，幂等键保证
   「同一汇率不无限建任务」；>5% 未复核前引擎只允许 FORECAST（不写正式成本）。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models.d1d7 import ExchangeRateHistory
from app.models.selection_pipeline import SelectionCostModel, SelectionItem
from app.services import strategy_config

MODEL_VERSION = "fx/1.0.0"

DEFAULT_PAIR = ("USD", "CNY")
SUPPORTED_PAIRS = (("USD", "CNY"), ("CNY", "USD"), ("EUR", "CNY"), ("GBP", "CNY"),
                   ("JPY", "CNY"), ("HKD", "CNY"), ("EUR", "USD"))
FX_SOURCES = ("MANUAL", "SCRIPT_IMPORT", "API_PROVIDER")
FX_RATE_TYPES = ("SPOT", "CENTRAL_PARITY", "MONTHLY_AVERAGE", "CONTRACT")
FX_API_URL = "https://open.er-api.com/v6/latest/USD"

#: 单笔超过这个幅度视为可疑报价（不参与计算，等人工确认）
OUTLIER_PCT = 0.15
#: 同一来源重复上报的去重窗口（分钟）
DEDUPE_WINDOW_MIN = 10
#: 汇率有效期（小时）：超过标 STALE
MAX_AGE_HOURS = 24

BANDS = ("RECORD", "NOTICE", "SIMULATE", "RECALC", "MANUAL_REVIEW")
BAND_LABELS = {
    "RECORD": "≤1%：只记录，不改成本",
    "NOTICE": "1–2%：提示相关人，不改成本",
    "SIMULATE": "2–3%：跑成本影响模拟（只模拟）",
    "RECALC": ">3%：触发成本重算（ACTUAL）",
    "MANUAL_REVIEW": ">5%：高风险，必须人工复核后才可重算",
}
ACTION_BY_BAND = {"RECORD": "NONE", "NOTICE": "NOTIFY", "SIMULATE": "SIMULATE",
                  "RECALC": "RECALC", "MANUAL_REVIEW": "REVIEW"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _f(v) -> float | None:
    return None if v is None else float(v)


# 兼容别名（fetch 内部使用）
_float_of = _f


def _pair_key(base: str, quote: str) -> str:
    return f"{base.upper()}/{quote.upper()}"


def classify_band(pct: float | None, thresholds: dict) -> tuple[str, str]:
    """波动幅度 → (band, action)。`pct` 取绝对值；None（首笔）→ RECORD。"""
    if pct is None:
        return "RECORD", ACTION_BY_BAND["RECORD"]
    p = abs(float(pct))
    if p <= float(thresholds["alert"]):
        band = "RECORD"
    elif p <= float(thresholds["notice"]):
        band = "NOTICE"
    elif p <= float(thresholds["recalc"]):
        band = "SIMULATE"
    elif p <= float(thresholds["high_risk"]):
        band = "RECALC"
    else:
        band = "MANUAL_REVIEW"
    return band, ACTION_BY_BAND[band]


def to_param_rate(base_ccy: str, quote_ccy: str, rate: float) -> tuple[float | None, str]:
    """把一对汇率折算成价格模型用的 `fx_rate`（1 USD = ? CNY）。

    只有 USD/CNY 能直接驱动成本重算；其它币种对只留痕，不猜着往模型里套。
    """
    b, q = base_ccy.upper(), quote_ccy.upper()
    if (b, q) == DEFAULT_PAIR:
        return float(rate), "直接使用（1 USD = rate CNY）"
    if (b, q) == ("CNY", "USD"):
        if float(rate) <= 0:
            return None, "汇率必须 > 0"
        return round(1.0 / float(rate), 8), "方向颠倒：按 1 USD = 1/rate CNY 折算"
    return None, f"{b}/{q} 不参与成本模型（模型以 USD 售价 + CNY 成本计价），仅留痕"


class FxService:
    """汇率写入、查询、波动评估与重算触发。"""

    def __init__(self, db: Session, org_id: int, user_id: int | None = None,
                 user_name: str | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.user_name = user_name

    # ------------------------------------------------------------ 写入
    def _prev(self, base: str, quote: str, *, before: datetime | None = None,
              only_valid: bool = True):
        """上一笔可比汇率。

        默认只与 **VALID** 记录比（可疑/已驳回的记录不参与任何对比与计算），
        否则一次异常报价会把后面所有正常行情都拖成「巨幅波动」。
        """
        q = (self.db.query(ExchangeRateHistory)
             .filter(ExchangeRateHistory.org_id == self.org_id,
                     ExchangeRateHistory.base_ccy == base.upper(),
                     ExchangeRateHistory.quote_ccy == quote.upper()))
        if only_valid:
            q = q.filter(ExchangeRateHistory.status == "VALID")
        if before is not None:
            q = q.filter(ExchangeRateHistory.collected_at < before)
        return q.order_by(ExchangeRateHistory.collected_at.desc(),
                          ExchangeRateHistory.id.desc()).first()

    def record(self, payload: dict) -> dict:
        base = (payload.get("base_ccy") or "").upper()
        quote = (payload.get("quote_ccy") or "").upper()
        rate = payload.get("rate")
        source = (payload.get("source") or "MANUAL").upper()
        rate_type = (payload.get("rate_type") or "SPOT").upper()

        if not base or not quote or len(base) != 3 or len(quote) != 3:
            raise ValueError("base_ccy / quote_ccy 必须是 3 位币种代码")
        if base == quote:
            raise ValueError("基准币种与目标币种不能相同")
        if rate is None or float(rate) <= 0:
            raise ValueError("汇率必须 > 0（未知时不要写，不要填 0）")
        if source not in FX_SOURCES:
            raise ValueError(f"来源只能是 {FX_SOURCES}")
        if rate_type not in FX_RATE_TYPES:
            raise ValueError(f"汇率类型只能是 {FX_RATE_TYPES}")

        collected_at = payload.get("collected_at") or _now()
        if isinstance(collected_at, str):
            collected_at = datetime.fromisoformat(collected_at)
        if collected_at.tzinfo is None:
            collected_at = collected_at.replace(tzinfo=timezone.utc)
        if collected_at > _now() + timedelta(minutes=5):
            raise ValueError("采集时间不能是未来（疑似录入错误）")

        # 去重：同来源 + 同窗口 + 同汇率 → 直接返回原记录，不新增
        window_start = collected_at - timedelta(minutes=DEDUPE_WINDOW_MIN)
        dup = (self.db.query(ExchangeRateHistory)
               .filter(ExchangeRateHistory.org_id == self.org_id,
                       ExchangeRateHistory.base_ccy == base,
                       ExchangeRateHistory.quote_ccy == quote,
                       ExchangeRateHistory.source == source,
                       ExchangeRateHistory.collected_at >= window_start,
                       ExchangeRateHistory.collected_at <= collected_at)
               .order_by(ExchangeRateHistory.id.desc()).first())
        if dup is not None and abs(float(dup.rate) - float(rate)) < 1e-9:
            return {"rate": dup, "dedupe": True, "band": None, "action": "NONE",
                    "note": f"去重：{base}/{quote} 在 {DEDUPE_WINDOW_MIN} 分钟内已有同值记录"}

        prev = self._prev(base, quote, before=collected_at)
        prev_rate = _f(prev.rate) if prev else None
        change = None
        status, status_note = "VALID", None
        if prev_rate:
            change = round((float(rate) - prev_rate) / prev_rate, 6)
            ratio = float(rate) / prev_rate
            if ratio > 10 or ratio < 0.1:
                status, status_note = "SUSPECT", "疑似方向颠倒（与上一笔比值异常），需人工确认"
            elif abs(change) > OUTLIER_PCT:
                status, status_note = "SUSPECT", (f"单笔波动 {change:+.2%} 超过 "
                                                  f"{OUTLIER_PCT:.0%} 阈值，疑似异常报价，需人工确认")
        thresholds = strategy_config.thresholds_for_fx(self.db, self.org_id,
                                                       pair=_pair_key(base, quote))
        band, action = classify_band(change, thresholds)
        if status != "VALID":
            band, action = "MANUAL_REVIEW" if status == "SUSPECT" else band, "REVIEW"

        row = ExchangeRateHistory(
            org_id=self.org_id, base_ccy=base, quote_ccy=quote, rate=rate,
            rate_type=rate_type, source=source,
            source_detail=(payload.get("source_detail") or "")[:300] or None,
            collected_at=collected_at,
            effective_at=payload.get("effective_at") or collected_at,
            status=status, status_note=status_note, prev_rate=prev_rate,
            change_rate=change, raw_payload=payload.get("raw_payload"),
            fetch_task_id=payload.get("fetch_task_id"),
            contains_test_data=bool(payload.get("contains_test_data", source == "MANUAL")),
        )
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)
        return {"rate": row, "dedupe": False, "band": band, "action": action,
                "thresholds_used": thresholds,
                "note": BAND_LABELS.get(band),
                "status_note": status_note}

    def import_batch(self, rows: list[dict]) -> dict:
        """脚本批量导入：逐条走同一套校验/去重/异常过滤，失败逐条报因。"""
        ok, dup, failed = [], [], []
        for item in rows:
            try:
                out = self.record({**item, "source": item.get("source") or "SCRIPT_IMPORT"})
                (dup if out["dedupe"] else ok).append(
                    {"id": out["rate"].id, "pair": _pair_key(out["rate"].base_ccy,
                                                             out["rate"].quote_ccy),
                     "rate": _f(out["rate"].rate), "status": out["rate"].status,
                     "band": out["band"]})
            except (ValueError, TypeError) as exc:
                failed.append({"row": item, "why": str(exc)[:300]})
        return {"imported": len(ok), "deduped": len(dup), "failed": len(failed),
                "items": ok, "deduped_items": dup, "failures": failed,
                "note": "导入不猜：校验失败的逐条返回原因"}

    def fetch_from_api(self, *, base: str = "USD", pairs: list[tuple[str, str]] | None = None,
                       url: str = FX_API_URL, fetcher=None, timeout: int = 10,
                       record: bool = True) -> dict:
        """真实行情源取数（默认 open.er-api.com，免费无 Key）。

        取不到就报错返回，**绝不生成假数据**；测试里通过 `fetcher` 注入桩。
        """
        fetcher = fetcher or _http_get_json
        try:
            payload = fetcher(url, timeout)
        except Exception as exc:                      # 网络/解析失败
            return {"ok": False, "error": f"行情源不可用：{str(exc)[:200]}", "saved": 0,
                    "note": "取数失败不写任何数据（不用模拟值冒充实时汇率）"}
        rates = (payload or {}).get("rates") or {}
        if not rates:
            return {"ok": False, "error": "行情源返回为空或格式不符", "saved": 0,
                    "raw": str(payload)[:300]}
        # 行情源以 `base`（默认 USD）为锚：rates[X] 表示 1 base = rates[X] X
        # 任意币种对用交叉汇率：rate(b→q) = rates[q] / rates[b]（rates[base] = 1）
        per_base = {k.upper(): float(v) for k, v in rates.items()}
        per_base.setdefault(base.upper(), 1.0)
        targets = pairs or [(b, q) for (b, q) in SUPPORTED_PAIRS if b == base]
        saved, skipped = [], []
        for b, q in targets:
            b, q = b.upper(), q.upper()
            if b not in per_base or q not in per_base:
                skipped.append({"pair": _pair_key(b, q), "why": "行情源未返回该币种"})
                continue
            rate = round(per_base[q] / per_base[b], 8)
            derived = _pair_key(b, q) != _pair_key(base, q)
            if not record:
                saved.append({"pair": _pair_key(b, q), "rate": rate, "dry_run": True,
                              "derived": derived})
                continue
            # 行情源同一发布时点 + 同值 → 视为未更新，不重复落库
            # （免费源通常一天一次更新，按 30 分钟轮询会产生一堆同值记录）
            unchanged = self._provider_unchanged(b, q, payload.get("time_last_update_utc"), rate)
            if unchanged is not None:
                skipped.append({"pair": _pair_key(b, q), "why": "行情源未更新（同一发布时点，值相同）",
                                "existing_id": unchanged})
                continue
            out = self.record({
                "base_ccy": b, "quote_ccy": q, "rate": rate,
                "source": "API_PROVIDER", "rate_type": "SPOT",
                "source_detail": (payload.get("provider") or url)[:300],
                "raw_payload": {"provider": payload.get("provider"),
                                "result": payload.get("result"),
                                "time_last_update_utc": payload.get("time_last_update_utc"),
                                "anchor": base.upper(), "rates": {b: per_base[b], q: per_base[q]},
                                "formula": f"{_pair_key(b, q)} = rates[{q}]/rates[{b}]",
                                "derived": derived},
                "contains_test_data": False,
            })
            saved.append({"id": out["rate"].id, "pair": _pair_key(b, q),
                          "rate": _float_of(out["rate"].rate), "status": out["rate"].status,
                          "band": out["band"], "action": out["action"],
                          "dedupe": out["dedupe"], "derived": derived})
        return {"ok": True, "provider": payload.get("provider") or url,
                "updated_at": payload.get("time_last_update_utc"),
                "saved": len(saved), "items": saved, "skipped": skipped,
                "note": "真实行情（API_PROVIDER），非模拟值"}

    def _provider_unchanged(self, base: str, quote: str, updated_at, rate: float):
        """同一行情发布时点、同一汇率 → 返回已存在记录 id（避免轮询刷重复行）。"""
        if not updated_at:
            return None
        rows = (self.db.query(ExchangeRateHistory)
                .filter(ExchangeRateHistory.org_id == self.org_id,
                        ExchangeRateHistory.base_ccy == base.upper(),
                        ExchangeRateHistory.quote_ccy == quote.upper(),
                        ExchangeRateHistory.source == "API_PROVIDER")
                .order_by(ExchangeRateHistory.id.desc()).limit(5).all())
        for row in rows:
            meta = row.raw_payload or {}
            if meta.get("time_last_update_utc") == updated_at and \
                    abs(float(row.rate) - float(rate)) < 1e-9:
                return row.id
        return None

    # ------------------------------------------------------------ 查询
    def rates(self, *, base: str | None = None, quote: str | None = None,
              status: str | None = None, limit: int = 50) -> list[ExchangeRateHistory]:
        q = self.db.query(ExchangeRateHistory).filter(ExchangeRateHistory.org_id == self.org_id)
        if base:
            q = q.filter(ExchangeRateHistory.base_ccy == base.upper())
        if quote:
            q = q.filter(ExchangeRateHistory.quote_ccy == quote.upper())
        if status:
            q = q.filter(ExchangeRateHistory.status == status.upper())
        return q.order_by(ExchangeRateHistory.collected_at.desc(),
                          ExchangeRateHistory.id.desc()).limit(limit).all()

    def rate(self, rate_id: int) -> ExchangeRateHistory:
        row = self.db.get(ExchangeRateHistory, rate_id)
        if row is None or row.org_id != self.org_id:
            raise LookupError(f"汇率记录 #{rate_id} 不存在")
        return row

    def latest(self, base: str = "USD", quote: str = "CNY", *,
               as_of: datetime | None = None, max_age_hours: int = MAX_AGE_HOURS) -> dict:
        """最新**有效**汇率；过旧标 STALE（不静默当最新），可疑/驳回的不返回。"""
        as_of = as_of or _now()
        q = (self.db.query(ExchangeRateHistory)
             .filter(ExchangeRateHistory.org_id == self.org_id,
                     ExchangeRateHistory.base_ccy == base.upper(),
                     ExchangeRateHistory.quote_ccy == quote.upper(),
                     ExchangeRateHistory.status.in_(("VALID", "STALE")),
                     ExchangeRateHistory.collected_at <= as_of)
             .order_by(ExchangeRateHistory.collected_at.desc(),
                       ExchangeRateHistory.id.desc()))
        row = q.first()
        if row is None:
            return {"pair": _pair_key(base, quote), "rate": None, "status": "MISSING",
                    "note": "没有有效汇率（不猜、不按 1 折算）", "source": None,
                    "collected_at": None}
        age = (as_of - row.collected_at).total_seconds() / 3600 if row.collected_at else None
        stale = age is not None and age > max_age_hours
        return {"pair": _pair_key(base, quote), "rate_id": row.id, "rate": _f(row.rate),
                "status": "STALE" if stale else "VALID",
                "source": row.source, "rate_type": row.rate_type,
                "collected_at": row.collected_at.isoformat() if row.collected_at else None,
                "effective_at": row.effective_at.isoformat() if row.effective_at else None,
                "age_hours": round(age, 2) if age is not None else None,
                "change_rate": _f(row.change_rate),
                "note": (f"已超过 {max_age_hours} 小时未更新，使用前需刷新" if stale
                         else None)}

    def convert(self, amount: float, from_ccy: str, to_ccy: str) -> dict:
        f, t = from_ccy.upper(), to_ccy.upper()
        if f == t:
            return {"amount": float(amount), "from": f, "to": t, "rate": 1.0,
                    "status": "OK", "path": "同币种"}
        direct = self.latest(f, t)
        if direct["rate"]:
            return {"amount": round(float(amount) * direct["rate"], 6), "from": f, "to": t,
                    "rate": direct["rate"], "status": direct["status"],
                    "path": f"{f}/{t} 直连", "rate_id": direct.get("rate_id")}
        inv = self.latest(t, f)
        if inv["rate"]:
            return {"amount": round(float(amount) / inv["rate"], 6), "from": f, "to": t,
                    "rate": round(1 / inv["rate"], 8), "status": inv["status"],
                    "path": f"{t}/{f} 取倒数", "rate_id": inv.get("rate_id")}
        return {"amount": None, "from": f, "to": t, "rate": None, "status": "MISSING",
                "path": None, "note": "缺该币种对汇率，不猜、不按 1 折算"}

    def evaluate(self, base: str = "USD", quote: str = "CNY") -> dict:
        """当前 vs 上一笔的波动评估（含分级、动作与阈值来源）。"""
        rows = self.rates(base=base, quote=quote, limit=2)
        if not rows:
            return {"pair": _pair_key(base, quote), "band": None, "action": "NONE",
                    "note": "暂无汇率记录"}
        cur = rows[0]
        prev = rows[1] if len(rows) > 1 else None
        change = _f(cur.change_rate)
        thresholds = strategy_config.thresholds_for_fx(self.db, self.org_id,
                                                       pair=_pair_key(base, quote))
        band, action = classify_band(change, thresholds)
        if cur.status in ("SUSPECT", "REJECTED"):
            band, action = "MANUAL_REVIEW", "REVIEW"
        return {"pair": _pair_key(base, quote), "rate_id": cur.id, "rate": _f(cur.rate),
                "prev_rate": _f(prev.rate) if prev else _f(cur.prev_rate),
                "change_rate": change, "status": cur.status,
                "band": band, "band_label": BAND_LABELS.get(band),
                "action": action, "thresholds": thresholds,
                "collected_at": cur.collected_at.isoformat() if cur.collected_at else None,
                "note": cur.status_note}

    def review(self, rate_id: int, *, result: str, note: str = "") -> ExchangeRateHistory:
        """人工复核（>5% 或可疑汇率）：通过则转 VALID 并标记复核，驳回则 REJECTED。"""
        if result not in ("APPROVED", "REJECTED"):
            raise ValueError("result 只能是 APPROVED / REJECTED")
        if result == "REJECTED" and not (note or "").strip():
            raise ValueError("驳回报价必须填写原因")
        row = self.rate(rate_id)
        raw = dict(row.raw_payload or {})
        raw["manual_review"] = {"result": result, "note": note[:1000],
                                "by_id": self.user_id, "by_name": self.user_name,
                                "at": _now().isoformat()}
        if result == "APPROVED":
            row.status = "VALID"
            row.status_note = f"人工复核通过：{note[:200]}" if note else "人工复核通过"
            raw["manual_review_approved"] = True
        else:
            row.status = "REJECTED"
            row.status_note = f"人工驳回：{note[:200]}"
            raw["manual_review_approved"] = False
        row.raw_payload = raw
        self.db.commit()
        self.db.refresh(row)
        return row

    # ------------------------------------------------------------ 分币种影响
    def impact(self, *, base: str = "USD", quote: str = "CNY", new_rate: float | None = None,
               item_ids: list[int] | None = None, limit: int = 5) -> dict:
        """分币种成本影响预览：采购/物流/仓储/平台/售价各自折算，禁止只乘总成本。"""
        latest = self.latest(base, quote)
        old_rate = latest["rate"]
        if new_rate is None:
            new_rate = old_rate
        if old_rate is None or new_rate is None:
            return {"pair": _pair_key(base, quote), "ok": False,
                    "note": "缺新旧汇率，无法给出影响（不猜）"}
        if base.upper() != "USD" or quote.upper() != "CNY":
            return {"pair": _pair_key(base, quote), "ok": False,
                    "note": "成本模型以 USD 售价 + CNY 成本计价，只有 USD/CNY 可直接预览影响"}
        q = self.db.query(SelectionItem).filter(SelectionItem.org_id == self.org_id)
        if item_ids:
            q = q.filter(SelectionItem.id.in_(item_ids))
        items = q.order_by(SelectionItem.id).limit(limit).all()
        rows = []
        for it in items:
            model = (self.db.query(SelectionCostModel)
                     .filter(SelectionCostModel.item_id == it.id)
                     .order_by(SelectionCostModel.id.desc()).first())
            if model is None:
                rows.append({"item_id": it.id, "asin": it.asin,
                             "note": "无测算记录，跳过（不猜）"})
                continue
            price = _f(model.selling_price)
            comps = {
                "purchase": {"label": "采购成本", "ccy": "CNY", "amount": _f(model.unit_cost)},
                "first_leg": {"label": "头程运费", "ccy": "CNY", "amount": _f(model.first_leg)},
                "last_leg": {"label": "尾程运费", "ccy": "CNY", "amount": _f(model.last_leg)},
                "fulfillment": {"label": "FBA 配送费", "ccy": "CNY", "amount": _f(model.fulfillment_fee)},
                "storage": {"label": "仓储分摊", "ccy": "CNY", "amount": _f(model.storage_share)},
                "ad_reserve": {"label": "广告预留", "ccy": "CNY", "amount": _f(model.ad_reserve)},
                "platform_fee": {"label": "平台佣金", "ccy": "USD",
                                 "amount": (round(price * _f(model.platform_fee_rate), 6)
                                            if price and model.platform_fee_rate is not None else None)},
                "supplier_quote": {"label": "供应商报价（按报价币种）",
                                   "ccy": (model.price_currency or "USD"),
                                   "amount": None, "note": "如供应商以非 CNY 报价，单独按报价币种折算"},
            }
            ccy_ok = {c: v["ccy"] for c, v in comps.items()}
            for name, c in comps.items():
                amt = c["amount"]
                if amt is None:
                    c.update({"old_usd": None, "new_usd": None, "delta_usd": None,
                              "delta_pct": None, "affected": False})
                    continue
                if c["ccy"] == "USD":
                    c.update({"old_usd": amt, "new_usd": amt, "delta_usd": 0.0,
                              "delta_pct": 0.0, "affected": False})
                elif c["ccy"] == "CNY":
                    old_usd = amt / old_rate
                    new_usd = amt / float(new_rate)
                    c.update({"old_usd": round(old_usd, 6), "new_usd": round(new_usd, 6),
                              "delta_usd": round(new_usd - old_usd, 6),
                              "delta_pct": (round((new_usd - old_usd) / old_usd, 6)
                                            if old_usd else None),
                              "affected": True})
                else:
                    conv = self.convert(amt, c["ccy"], "USD")
                    c.update({"old_usd": conv["amount"], "new_usd": conv["amount"],
                              "delta_usd": 0.0 if conv["amount"] is not None else None,
                              "delta_pct": 0.0 if conv["amount"] is not None else None,
                              "affected": False,
                              "note": f"{c['ccy']} 报价按 {c['ccy']}/USD 折算，不随 USD/CNY 变化"})
            old_total = sum(c["old_usd"] for c in comps.values() if c["old_usd"] is not None)
            new_total = sum(c["new_usd"] for c in comps.values() if c["new_usd"] is not None)
            blanket = round(old_total * (float(new_rate) / old_rate), 6)
            rows.append({
                "item_id": it.id, "asin": it.asin, "title": it.title,
                "price_currency": model.price_currency, "selling_price": price,
                "old_rate": old_rate, "new_rate": float(new_rate),
                "rate_change_pct": round((float(new_rate) - old_rate) / old_rate, 6),
                "components": {k: {**v, "ccy": ccy_ok[k]} for k, v in comps.items()},
                "old_cost_usd": round(old_total, 6),
                "new_cost_usd": round(new_total, 6),
                "split_delta_usd": round(new_total - old_total, 6),
                # 反面口径：把总成本整体乘汇率变化 —— 这里给出来是为了证明两者不同
                "blanket_delta_usd": round(blanket - old_total, 6),
                "blanket_differs": abs((new_total - old_total) - (blanket - old_total)) > 1e-6,
            })
        return {"pair": _pair_key(base, quote), "ok": True,
                "old_rate": old_rate, "new_rate": float(new_rate),
                "rate_source": latest.get("source"), "rate_status": latest.get("status"),
                "items": rows,
                "method": ("分币种：CNY 成本按 1 USD = rate CNY 逐项折算，USD 项（售价/平台佣金）不动；"
                           "blanket 口径仅作对照，正式成本一律用分币种结果"),
                "model_version": MODEL_VERSION}

    # ------------------------------------------------------------ 触发
    def recalc(self, *, base: str = "USD", quote: str = "CNY", rate_id: int | None = None,
               item_ids: list[int] | None = None,
               run_async: bool = False, force: bool = False) -> dict:
        """按波动分级决定动作：只记录 / 提示 / 模拟 / 重算 / 人工复核。"""
        if rate_id is not None:
            row = self.rate(rate_id)
            ev = {"pair": _pair_key(row.base_ccy, row.quote_ccy), "rate_id": row.id,
                  "rate": _f(row.rate), "change_rate": _f(row.change_rate),
                  "status": row.status, "band": None,
                  "collected_at": row.collected_at.isoformat() if row.collected_at else None}
            ev.update(self.evaluate(row.base_ccy, row.quote_ccy))
            ev["rate_id"] = row.id
        else:
            ev = self.evaluate(base, quote)
            row = self.rate(ev["rate_id"]) if ev.get("rate_id") else None
        if row is None:
            return {"action": "NONE", "ok": False, "note": "没有可用的汇率记录"}

        param_rate, direction_note = to_param_rate(row.base_ccy, row.quote_ccy, _f(row.rate))
        base_out = {"pair": ev["pair"], "rate_id": row.id, "rate": _f(row.rate),
                    "change_rate": ev.get("change_rate"), "band": ev.get("band"),
                    "band_label": ev.get("band_label"), "thresholds": ev.get("thresholds"),
                    "direction_note": direction_note}
        if ev.get("band") in ("RECORD", "NOTICE"):
            return {**base_out, "action": "NONE" if ev["band"] == "RECORD" else "NOTIFY",
                    "ok": True,
                    "note": ("波动 ≤1%：只记录，不改任何成本" if ev["band"] == "RECORD"
                             else "波动 1–2%：已提示，成本不动")}
        approved = bool((row.raw_payload or {}).get("manual_review_approved"))
        if ev.get("band") == "MANUAL_REVIEW" and not approved:
            return {**base_out, "action": "REVIEW", "ok": False,
                    "note": ("波动 >5% 或汇率可疑：必须人工复核后才可重算，当前不改任何成本")}
        if param_rate is None:
            return {**base_out, "action": "NONE", "ok": False,
                    "note": direction_note}
        if ev.get("band") == "SIMULATE":
            from app.services.scenario_service import ScenarioService
            preview = ScenarioService(self.db, self.org_id, self.user_id, self.user_name
                                      ).simulate({
                "item_id": self._sample_item_id() or 0,
                "overrides": {"PESSIMISTIC": {"fx_pct": float(ev.get("change_rate") or 0)},
                              "BASELINE": {"fx_pct": float(ev.get("change_rate") or 0)}},
            }) if self._sample_item_id() else None
            return {**base_out, "action": "SIMULATE", "ok": True,
                    "simulation": preview,
                    "note": "波动 2–3%：已跑成本影响模拟（FORECAST/SIMULATED），正式成本不动"}

        # >3% 且 ≤5%（或已复核通过）：走统一重算引擎，FX_CHANGED + 汇率行 id 作为事件
        from app.services.recalc_engine import RecalcEngine
        try:
            out = RecalcEngine(self.db, self.org_id, self.user_id, self.user_name).trigger(
                "FX_CHANGED", row.id,
                affected_product_ids=(item_ids or None),
                calculation_mode="ACTUAL", run_async=run_async,
                reason=(f"{row.base_ccy}/{row.quote_ccy} 由 {_f(row.prev_rate) or '—'} 变为 "
                        f"{_f(row.rate)}（{float(row.change_rate or 0):+.2%}）触发重算"),
                force=force,
                event_payload={"param_key": "fx_rate", "change_pct": _f(row.change_rate),
                               "new_rate": _f(row.rate), "pair": ev["pair"],
                               "param_rate": param_rate},
            )
        except Exception as exc:      # 失败留痕，可人工重跑
            return {**base_out, "action": "RECALC", "ok": False,
                    "error": f"重算失败：{str(exc)[:300]}",
                    "note": "可调用同一接口 force=true 人工重跑（同一汇率不新建任务）"}
        task = out["task"]
        return {**base_out, "action": "RECALC", "ok": True,
                "param_rate": param_rate,
                "recalc_task_id": task.id, "recalc_status": task.status,
                "idempotency_hit": out.get("idempotency_hit"),
                "affected_item_count": task.affected_item_count,
                "note": ("已触发 ACTUAL 重算（分币种逐项折算）" if not out.get("idempotency_hit")
                         else f"同一汇率已有任务 #{task.id}，未重复建任务")}

    def _sample_item_id(self) -> int | None:
        row = (self.db.query(SelectionItem.id)
               .filter(SelectionItem.org_id == self.org_id)
               .order_by(SelectionItem.id).first())
        return row[0] if row else None

    # ------------------------------------------------------------ 告警
    def alerts(self, *, band: str | None = None, limit: int = 50) -> list[dict]:
        """波动告警：把最近若干笔按当前阈值重新分级（阈值改了也不回改历史数据）。"""
        rows = self.rates(limit=200)
        out = []
        for r in rows:
            th = strategy_config.thresholds_for_fx(self.db, self.org_id,
                                                   pair=_pair_key(r.base_ccy, r.quote_ccy))
            band_, action = classify_band(_f(r.change_rate), th)
            if r.status in ("SUSPECT", "REJECTED"):
                band_, action = "MANUAL_REVIEW", "REVIEW"
            if band_ == "RECORD":
                continue
            if band and band_ != band_:
                continue
            out.append({"rate_id": r.id, "pair": _pair_key(r.base_ccy, r.quote_ccy),
                        "rate": _f(r.rate), "prev_rate": _f(r.prev_rate),
                        "change_rate": _f(r.change_rate), "band": band_,
                        "band_label": BAND_LABELS.get(band_), "action": action,
                        "status": r.status, "status_note": r.status_note,
                        "source": r.source,
                        "collected_at": r.collected_at.isoformat() if r.collected_at else None})
            if len(out) >= limit:
                break
        return out


def _http_get_json(url: str, timeout: int = 10) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "CrossBorder-AI-Hub/fx"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:   # noqa: S310 —— 固定行情源
        return json.loads(resp.read().decode("utf-8"))


def rate_dict(r: ExchangeRateHistory) -> dict:
    return {
        "id": r.id,
        "pair": _pair_key(r.base_ccy, r.quote_ccy),
        "base_ccy": r.base_ccy, "quote_ccy": r.quote_ccy, "rate": _f(r.rate),
        "direction": f"1 {r.base_ccy} = {_f(r.rate)} {r.quote_ccy}",
        "rate_type": r.rate_type, "source": r.source, "source_detail": r.source_detail,
        "collected_at": r.collected_at.isoformat() if r.collected_at else None,
        "effective_at": r.effective_at.isoformat() if r.effective_at else None,
        "status": r.status, "status_note": r.status_note,
        "prev_rate": _f(r.prev_rate), "change_rate": _f(r.change_rate),
        "fetch_task_id": r.fetch_task_id, "contains_test_data": r.contains_test_data,
    }


__all__ = ["FxService", "rate_dict", "classify_band", "to_param_rate", "BANDS",
           "BAND_LABELS", "ACTION_BY_BAND", "FX_SOURCES", "FX_RATE_TYPES",
           "SUPPORTED_PAIRS", "DEFAULT_PAIR", "OUTLIER_PCT", "MODEL_VERSION"]
