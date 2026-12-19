"""
各 Agent 的动作 → 技能步骤计划（阶段六）。

计划是一串有序的技能节点，每一步声明：

* ``skill``  —— 必须在 ``app.skills.registry`` 注册（节点即技能）
* ``params`` —— 可调用对象 ``(payload, prior_results) -> dict``

图运行时把每一步变成节点并在其间路由；业务逻辑仍留在既有 service 中（M1–M4/M7 只改调用链）。
"""
from __future__ import annotations

from typing import Any, Callable

ParamsFn = Callable[[dict, list[dict]], dict]


def _fixed(**kwargs) -> ParamsFn:
    def build(payload: dict, prior: list[dict]) -> dict:
        out = {}
        for key, value in kwargs.items():
            if callable(value):
                out[key] = value(payload, prior)
            elif isinstance(value, str) and value.startswith("$"):
                out[key] = payload.get(value[1:])
            else:
                out[key] = value
        return out
    return build


def _payload(*keys: str) -> ParamsFn:
    def build(payload: dict, prior: list[dict]) -> dict:
        return {k: payload.get(k) for k in keys if payload.get(k) is not None}
    return build


def _first_result(prior: list[dict]) -> dict:
    return (prior[0] if prior else {}) or {}


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


# --------------------------------------------------------------------- 计划
def prior_conv(prior: list[dict]) -> int | None:
    """从先前节点的结果里取回传下去的会话 ID（消息接入节点会创建会话）。"""
    for item in prior or []:
        if isinstance(item, dict) and item.get("conversation_id"):
            return int(item["conversation_id"])
    return None


def _msg(p: dict, prior: list[dict] | None = None) -> str:
    """客服文本参数兼容：content / message / query 三种写法都接受。"""
    p = p or {}
    return p.get("content") or p.get("message") or p.get("query") or ""


CUSTOMER_SERVICE = {
    "ingest_message": [{"skill": "cs.message_ingest", "params": _payload("content", "message",
                                                                        "conversation_id",
                                                                        "buyer_id", "language")}],
    "search_knowledge": [{"skill": "knowledge.search",
                          "params": _fixed(query=_msg,
                                           top_k=lambda p, r: int(p.get("top_k", 4)))}],
    "draft_reply": [
        {"skill": "knowledge.search",
         "params": _fixed(query=_msg, top_k=lambda p, r: int(p.get("top_k", 4)))},
        {"skill": "cs.order_verify", "params": _fixed(content=_msg)},
        {"skill": "cs.reply_draft", "params": _fixed(
            content=_msg,
            conversation_id=lambda p, r: p.get("conversation_id") or (prior_conv(r)),
            buyer_id=lambda p, r: p.get("buyer_id"),
            channel=lambda p, r: p.get("channel", "EMAIL"))},
    ],
    "translate": [{"skill": "cs.translate", "params": _fixed(
        text=lambda p, r: p.get("text") or _msg(p, r),
        target_language=lambda p, r: p.get("target_language", "en"))}],
    "recommend_products": [{"skill": "cs.recommend_products", "params": _fixed(
        query=lambda p, r: p.get("query") or _msg(p, r),
        budget=lambda p, r: p.get("budget"),
        store_code=lambda p, r: p.get("store_code"),
        limit=lambda p, r: int(p.get("limit", 3)))}],
    "verify_order": [{"skill": "cs.order_verify",
                      "params": _fixed(content=lambda p, r: p.get("order_no") or _msg(p, r))}],
}

DASHBOARD = {
    "plan_layout": [{"skill": "dashboard.plan_layout", "params": _payload("description")}],
    "run_cards": [{"skill": "dashboard.run_cards",
                   "params": _fixed(cards=lambda p, r: p.get("cards", []),
                                    days=lambda p, r: int(p.get("days", 30)))}],
    "describe_card": [{"skill": "dashboard.describe_card", "params": _fixed(
        card_type=lambda p, r: p["card_type"],
        days=lambda p, r: int(p.get("days", 30)),
        config=lambda p, r: p.get("config"))}],
    "revert_version": [{"skill": "dashboard.revert_version", "params": _fixed(
        dashboard_id=lambda p, r: int(p["dashboard_id"]),
        version=lambda p, r: int(p["version"]))}],
}

BUSINESS_INTELLIGENCE = {
    "manage_metric": [{"skill": "bi.manage_metric", "params": _fixed(
        action=lambda p, r: p.get("action", "list"),
        metric_code=lambda p, r: p.get("metric_code"),
        payload=lambda p, r: p.get("payload") or {})}],
    "manage_simulation": [{"skill": "bi.manage_simulation", "params": _fixed(
        action=lambda p, r: p.get("action", "list"),
        app_code=lambda p, r: p.get("app_code"),
        payload=lambda p, r: p.get("payload") or {})}],
    "trained_sql": [{"skill": "bi.trained_sql", "params": _fixed(
        question=lambda p, r: p.get("question", ""),
        action=lambda p, r: p.get("action", "run"),
        id=lambda p, r: p.get("id"),
        sql=lambda p, r: p.get("sql"),
        chart_type=lambda p, r: p.get("chart_type"),
        is_active=lambda p, r: p.get("is_active"))}],
    "ask": [
        {"skill": "bi.plan_query", "params": _fixed(question=lambda p, r: p.get("question", ""))},
        {"skill": "bi.answer", "params": _fixed(question=lambda p, r: p.get("question", ""),
                                                conversation_id=lambda p, r: p.get("conversation_id"))},
    ],
    "recall": [{"skill": "bi.recall", "params": _payload("conversation_id")}],
    "remember": [{"skill": "bi.remember", "params": _payload("conversation_id", "role", "content",
                                                             "intent")}],
}

PRODUCT_SELECTION = {
    # 新的工作台商品管线分析合并为单个批处理 Skill，减少远程数据库往返与运行日志提交。
    "screen_market": [{"skill": "selection.screen_market", "params": _fixed(
        query=lambda p, r: p.get("query") or p.get("question") or p.get("message") or p.get("content"),
        market=lambda p, r: p.get("market"),
        category=lambda p, r: p.get("category"),
        run_id=lambda p, r: p.get("run_id"),
        max_items=lambda p, r: int(p["max_items"]) if p.get("max_items") not in (None, "") else None,
        include_test_data=lambda p, r: _as_bool(p.get("include_test_data", False)))}],
    "analyze": [{"skill": "selection.analyze", "params": _payload(
        "profile_id", "weights", "include_test_data")}],
    "profit_calc": [{"skill": "selection.profit_calc", "params": _payload(
        "net_revenue", "unit_cost", "units_sold", "platform_fee_rate", "logistics_cost", "currency")}],
    "import": [{"skill": "selection.import", "params": _payload(
        "profile_id", "file_name", "content_base64", "source_type")}],
}

SALES_FORECAST = {
    "collect_actuals": [{"skill": "forecast.collect_actuals", "params": _fixed(
        run_id=lambda p, r: int(p["run_id"]))}],
    "export_json": [{"skill": "forecast.export_json", "params": _fixed(
        run_id=lambda p, r: int(p["run_id"]))}],
    "sku_history": [{"skill": "forecast.sku_history",
                     "params": _fixed(sku_id=lambda p, r: int(p["sku_id"]),
                                      days=lambda p, r: int(p.get("days", 90)))}],
    "execute": [{"skill": "forecast.execute", "params": _fixed(
        model_id=lambda p, r: int(p["model_id"]),
        horizon_days=lambda p, r: int(p.get("horizon_days", 7)),
        sku_ids=lambda p, r: p.get("sku_ids"))}],
}

REPLENISHMENT = {
    "preview": [{"skill": "replenishment.calculate", "params": _fixed(
        sku_id=lambda p, r: int(p["sku_id"]),
        plan_type=lambda p, r: p.get("plan_type", "SMART"))}],
    "preview_v2": [{"skill": "replenishment.calculate_v2", "params": _fixed(
        sku_ids=lambda p, r: p.get("sku_ids") or [int(p["sku_id"])],
        plan_type=lambda p, r: p.get("plan_type", "SMART"),
        forecast_task_id=lambda p, r: p.get("forecast_task_id"),
        rule_id=lambda p, r: p.get("rule_id"))}],
    "route_compare": [{"skill": "replenishment.route_compare", "params": _fixed(
        sku_id=lambda p, r: int(p["sku_id"]),
        qty=lambda p, r: p.get("qty"),
        store_id=lambda p, r: p.get("store_id"),
        forecast_run_id=lambda p, r: p.get("forecast_run_id"),
        safety_days=lambda p, r: int(p.get("safety_days", 7)))}],
    "ai_note": [{"skill": "replenishment.ai_note", "params": _fixed(
        plan_id=lambda p, r: int(p["plan_id"]))}],
}

CONTENT_GENERATION = {
    "sales_points": [{"skill": "content.sales_points", "params": _payload("product_id")}],
    "listing": [{"skill": "content.generate_listing", "params": _payload(
        "product_id", "platform_code", "language", "tone")}],
    "multi_language": [{"skill": "content.generate_multi_language", "params": _payload(
        "product_id", "languages", "markets", "platform_code")}],
    "translate": [{"skill": "content.translate", "params": _payload(
        "text", "languages", "markets", "platform_code")}],
    "video": [{"skill": "content.generate_video", "params": _payload("product_id", "prompt")}],
    "image_prompt": [{"skill": "content.generate_image_prompt", "params": _payload("product_id")}],
    "image": [{"skill": "content.generate_image", "params": _payload(
        "product_id", "prompt", "size", "style")}],
    "compliance": [{"skill": "content.compliance", "params": _payload("task_id")}],
}

PLANS: dict[str, dict[str, list[dict]]] = {
    "customer_service": CUSTOMER_SERVICE,
    "dashboard": DASHBOARD,
    "business_intelligence": BUSINESS_INTELLIGENCE,
    "product_selection": PRODUCT_SELECTION,
    "sales_forecast": SALES_FORECAST,
    "replenishment": REPLENISHMENT,
    "content_generation": CONTENT_GENERATION,
}

# 需要人工审批才能继续的动作（Agent 只能产出草稿/建议）
APPROVAL_ACTIONS: dict[str, set[str]] = {
    "customer_service": {"draft_reply"},
    "product_selection": {"screen_market", "analyze"},
    "content_generation": {"listing", "image", "compliance"},
    "replenishment": {"preview", "preview_v2", "ai_note"},
}

# 未显式给 action 时的默认动作
DEFAULT_ACTION: dict[str, str] = {
    "customer_service": "ingest_message",
    "dashboard": "plan_layout",
    "business_intelligence": "ask",
    "product_selection": "screen_market",
    "sales_forecast": "sku_history",
    "replenishment": "preview",
    "content_generation": "sales_points",
}


def resolve_action(agent_id: str, payload: dict) -> str:
    action = payload.get("action")
    if action:
        return str(action)
    return DEFAULT_ACTION.get(agent_id, "")


def plan_for(agent_id: str, action: str) -> list[dict] | None:
    return PLANS.get(agent_id, {}).get(action)


def available_actions(agent_id: str) -> list[str]:
    return sorted(PLANS.get(agent_id, {}).keys())


def requires_approval(agent_id: str, action: str) -> bool:
    return action in APPROVAL_ACTIONS.get(agent_id, set())


def describe_plans(agent_id: str) -> list[dict]:
    out = []
    for action, steps in PLANS.get(agent_id, {}).items():
        out.append({"action": action,
                    "steps": [s["skill"] for s in steps],
                    "requires_approval": requires_approval(agent_id, action)})
    return sorted(out, key=lambda x: x["action"])


def _unused(_: Any) -> None:  # pragma: no cover —— 保持导入面显式
    return None
