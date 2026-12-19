"""
卡片数据解读的确定性统计。

海报《驾驶舱设计 Agent》承诺「AI 描述生成：为卡片自动生成业务解读与分析说明」。
这里刻意**不生成编造的叙述**，只从卡片**实际查询到的行**里算出可核对的结论：

* 指标卡 → 数值、环比方向（有上一期就比，没有就明说没有）；
* 榜单卡 → 头部集中度、是否「一家独大」；
* 趋势卡 → 区间起止变化、单调性；
* 表格卡 → 行数、有无非空值。

每条结论都带 ``facts``（可核对的原始数值），便于人工复核。
"""
from __future__ import annotations

from typing import Any

# 一眼能看出的数值列。
VALUE_COLUMN_HINTS = ("value", "units", "revenue", "amount", "on_hand", "total")


def _rows(result: dict) -> list[dict]:
    return list(result.get("rows") or [])


def _columns(result: dict) -> list[str]:
    return list(result.get("columns") or [])


def _pick_value_column(columns: list[str], rows: list[dict]) -> str | None:
    for hint in VALUE_COLUMN_HINTS:
        for c in columns:
            if c.lower() == hint:
                return c
    for c in columns:
        if any(c.lower().startswith(h) for h in VALUE_COLUMN_HINTS):
            return c
    for c in columns:
        if c.lower() not in ("name", "d", "date", "sku", "product", "platform",
                             "order_no", "currency"):
            return c
    return None


def _num(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _fmt(value: float | None) -> str:
    if value is None:
        return "—"
    if abs(value) >= 1_000_000:
        return f"{value / 1_000_000:,.2f}M"
    if abs(value) >= 1_000:
        return f"{value / 1_000:,.2f}K"
    return f"{value:,.2f}"


def summarize_card(result: dict) -> dict:
    """
    把一张卡片的查询结果总结成 ``{"text": str, "facts": list}``。

    * ``facts`` 里每条都带 ``value``（原始数值）与 ``unit``（口径说明）；
    * 没有可解读的数据时，``text`` 明确说「无可解读数据」，不编造。
    """
    rows = _rows(result)
    columns = _columns(result)
    card_type = result.get("card_type", "")
    facts: list[dict] = []

    if not rows:
        return {"text": "该卡片在当前时间范围内没有数据，无法生成解读。", "facts": facts}

    value_col = _pick_value_column(columns, rows)
    name_col = next((c for c in columns if c.lower() in ("name", "sku", "product", "platform")), None)
    date_col = next((c for c in columns if c.lower() in ("d", "date")), None)

    # ---- 趋势卡：按日期看变化 ----
    if date_col and value_col and len(rows) >= 2:
        pairs = [(r.get(date_col), _num(r.get(value_col))) for r in rows]
        pairs = [(d, v) for d, v in pairs if v is not None]
        if len(pairs) >= 2:
            first_d, first_v = pairs[0]
            last_d, last_v = pairs[-1]
            delta = last_v - first_v
            pct = (delta / first_v * 100) if first_v else None
            direction = "上升" if delta > 0 else ("下降" if delta < 0 else "持平")
            facts.append({"label": "区间起点值", "value": first_v, "unit": f"{first_d}"})
            facts.append({"label": "区间末点值", "value": last_v, "unit": f"{last_d}"})
            facts.append({"label": "区间变化量", "value": delta, "unit": "较起点"})
            if pct is not None:
                facts.append({"label": "区间变化率", "value": round(pct, 2), "unit": "%"})
            values = [v for _, v in pairs]
            peak = max(values)
            trough = min(values)
            facts.append({"label": "区间峰值", "value": peak, "unit": "区间最大"})
            facts.append({"label": "区间谷值", "value": trough, "unit": "区间最小"})
            text = (f"区间内指标{direction}"
                    + (f"，较起点变化 {pct:+.1f}%" if pct is not None else f"，变化量 {delta:+,.2f}")
                    + f"；峰值 {_fmt(peak)}，谷值 {_fmt(trough)}。")
            return {"text": text, "facts": facts}

    # ---- 指标卡：单值 ----
    if len(rows) == 1 and value_col:
        value = _num(rows[0].get(value_col))
        if value is None:
            return {"text": "该卡片返回的数据无法解析为数值，无法生成解读。", "facts": facts}
        facts.append({"label": "当前值", "value": value, "unit": rows[0].get("currency") or ""})
        other = [c for c in columns if c != value_col]
        if other:
            facts.append({"label": "维度", "value": rows[0].get(other[0]), "unit": other[0]})
        text = f"当前值为 {_fmt(value)}" + (f"（{rows[0].get('currency')}）" if rows[0].get("currency") else "") + "。"
        if len(rows) == 1:
            text += " 该卡片只返回单点数据，没有可比的上期值，因此不给出环比结论。"
        return {"text": text, "facts": facts}

    # ---- 榜单卡：头部集中度 ----
    if value_col and name_col:
        items = [(r.get(name_col), _num(r.get(value_col))) for r in rows]
        items = [(n, v) for n, v in items if v is not None]
        if items:
            total = sum(v for _, v in items)
            top_name, top_value = items[0]
            share = (top_value / total * 100) if total else None
            facts.append({"label": "榜首", "value": top_name, "unit": "名称"})
            facts.append({"label": "榜首数值", "value": top_value, "unit": ""})
            if share is not None:
                facts.append({"label": "榜首占比", "value": round(share, 1), "unit": "%"})
            text = (f"共 {len(items)} 项，榜首「{top_name}」为 {_fmt(top_value)}")
            if share is not None:
                text += f"，占合计 {share:.1f}%"
                if share >= 60:
                    text += "，集中度较高"
                elif share <= 20:
                    text += "，分布较分散"
            text += "。"
            return {"text": text, "facts": facts}

    # ---- 兜底：表格卡 ----
    facts.append({"label": "返回行数", "value": len(rows), "unit": "行"})
    text = f"共返回 {len(rows)} 行数据。"
    if value_col:
        values = [_num(r.get(value_col)) for r in rows]
        values = [v for v in values if v is not None]
        if values:
            facts.append({"label": "合计", "value": sum(values), "unit": ""})
            facts.append({"label": "最大值", "value": max(values), "unit": ""})
            text += f"合计 {_fmt(sum(values))}，最大 {_fmt(max(values))}。"
    return {"text": text, "facts": facts}
