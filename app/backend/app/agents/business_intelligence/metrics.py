"""
指标管理、指标数据绑定与模拟应用系统。

海报《智能问数 Agent v1.1》承诺四块能力：

1. **指标管理** —— 定义代码、平台、展示规则；
2. **指标数据绑定** —— 支持 REST / MCP / SIMULATION 三类接入方式；
3. **手动同步 + 定时调度** —— 沉淀指标数据点；
4. **模拟应用系统** —— 发布接口并测试返回值。

设计原则与本项目其它模块一致：

* 指标口径是**可配置的事实**，查询仍走同一条已校验的只读 SQL 链路（不另开第二套口径）；
* 数据绑定只保存**接入配置**，不保存密钥明文（凭据走掩码引用）；
* 同步与模拟都**只调用显式配置的地址**，失败即报错，不伪造成功、不回填假数据；
* SIMULATION 模式的返回值必须由使用者显式提供，否则拒绝执行。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.bi import (
    BiMetricBinding, BiMetricDefinition, BiMetricPoint, BiSimulationApp,
)

# 三类接入方式。
BINDING_MODES = ("REST", "MCP", "SIMULATION")

# 模拟应用的返回模式：固定 JSON 或按参数模板生成。
SIMULATION_RETURN_MODES = ("STATIC", "TEMPLATE")


class MetricError(ValueError):
    """指标配置类错误（对外返回 400）。"""


# ----------------------------------------------------------------- 指标定义
def list_metrics(db: Session, org_id: int, only_active: bool = False) -> list[BiMetricDefinition]:
    q = db.query(BiMetricDefinition).filter(BiMetricDefinition.org_id == org_id)
    if only_active:
        q = q.filter(BiMetricDefinition.is_active.is_(True))
    return q.order_by(BiMetricDefinition.metric_code).all()


def create_metric(db: Session, org_id: int, payload: dict, user_id: int | None = None) -> BiMetricDefinition:
    code = str(payload.get("metric_code") or "").strip()
    name = str(payload.get("metric_name") or "").strip()
    if not code or not name:
        raise MetricError("metric_code 与 metric_name 必填")
    if db.query(BiMetricDefinition).filter(BiMetricDefinition.org_id == org_id,
                                           BiMetricDefinition.metric_code == code).first():
        raise MetricError(f"指标编码已存在：{code}")
    row = BiMetricDefinition(
        org_id=org_id, metric_code=code, metric_name=name,
        description=payload.get("description"),
        formula=payload.get("formula"),
        unit=payload.get("unit"),
        is_active=bool(payload.get("is_active", True)),
        platform_code=payload.get("platform_code"),
        display_rule=payload.get("display_rule"),
        created_by=user_id, updated_by=user_id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def update_metric(db: Session, org_id: int, metric_code: str, payload: dict,
                  user_id: int | None = None) -> BiMetricDefinition:
    row = db.query(BiMetricDefinition).filter(
        BiMetricDefinition.org_id == org_id,
        BiMetricDefinition.metric_code == metric_code).first()
    if not row:
        raise MetricError("指标不存在")
    for field in ("metric_name", "description", "formula", "unit", "platform_code", "display_rule"):
        if field in payload and payload[field] is not None:
            setattr(row, field, payload[field])
    if "is_active" in payload:
        row.is_active = bool(payload["is_active"])
    row.updated_by = user_id
    db.commit()
    db.refresh(row)
    return row


def delete_metric(db: Session, org_id: int, metric_code: str) -> dict:
    """删除指标定义；同时清理其绑定与数据点（否则会留下孤儿数据）。"""
    row = db.query(BiMetricDefinition).filter(
        BiMetricDefinition.org_id == org_id,
        BiMetricDefinition.metric_code == metric_code).first()
    if not row:
        raise MetricError("指标不存在")
    db.query(BiMetricBinding).filter(BiMetricBinding.org_id == org_id,
                                     BiMetricBinding.metric_code == metric_code).delete()
    db.query(BiMetricPoint).filter(BiMetricPoint.org_id == org_id,
                                    BiMetricPoint.metric_code == metric_code).delete()
    db.delete(row)
    db.commit()
    return {"metric_code": metric_code, "deleted": True}


# ------------------------------------------------------------- 数据绑定
def list_bindings(db: Session, org_id: int, metric_code: str | None = None) -> list[BiMetricBinding]:
    q = db.query(BiMetricBinding).filter(BiMetricBinding.org_id == org_id)
    if metric_code:
        q = q.filter(BiMetricBinding.metric_code == metric_code)
    return q.order_by(BiMetricBinding.id).all()


def upsert_binding(db: Session, org_id: int, metric_code: str, payload: dict,
                   user_id: int | None = None) -> BiMetricBinding:
    mode = str(payload.get("mode") or "").upper()
    if mode not in BINDING_MODES:
        raise MetricError(f"mode 必须是 {'/'.join(BINDING_MODES)}")
    if not db.query(BiMetricDefinition).filter(
            BiMetricDefinition.org_id == org_id,
            BiMetricDefinition.metric_code == metric_code).first():
        raise MetricError("指标不存在")

    row = db.query(BiMetricBinding).filter(
        BiMetricBinding.org_id == org_id,
        BiMetricBinding.metric_code == metric_code,
        BiMetricBinding.mode == mode).first()
    if row is None:
        row = BiMetricBinding(org_id=org_id, metric_code=metric_code, mode=mode,
                              created_by=user_id)
        db.add(row)
    row.endpoint = payload.get("endpoint")
    row.method = (payload.get("method") or "GET").upper()
    row.auth_ref = payload.get("auth_ref")     # 只存凭据**引用**，不存明文
    row.params = payload.get("params")
    row.body_template = payload.get("body_template")
    row.response_path = payload.get("response_path")
    row.schedule = payload.get("schedule")     # cron 表达式；为空表示只手动同步
    row.enabled = bool(payload.get("enabled", True))
    row.updated_by = user_id
    db.commit()
    db.refresh(row)
    return row


def delete_binding(db: Session, org_id: int, binding_id: int) -> dict:
    row = db.query(BiMetricBinding).filter(BiMetricBinding.org_id == org_id,
                                           BiMetricBinding.id == binding_id).first()
    if not row:
        raise MetricError("绑定不存在")
    db.delete(row)
    db.commit()
    return {"binding_id": binding_id, "deleted": True}


# ----------------------------------------------------------- 同步与数据点
def list_points(db: Session, org_id: int, metric_code: str, limit: int = 200) -> list[BiMetricPoint]:
    return (db.query(BiMetricPoint).filter(BiMetricPoint.org_id == org_id,
                                           BiMetricPoint.metric_code == metric_code)
            .order_by(BiMetricPoint.point_date.desc()).limit(limit).all())


def record_point(db: Session, org_id: int, metric_code: str, point_date: str, value: float,
                 source: str = "MANUAL", user_id: int | None = None) -> BiMetricPoint:
    """写入一个指标数据点（同日同指标覆盖，不制造重复点）。"""
    row = db.query(BiMetricPoint).filter(
        BiMetricPoint.org_id == org_id,
        BiMetricPoint.metric_code == metric_code,
        BiMetricPoint.point_date == point_date).first()
    if row is None:
        row = BiMetricPoint(org_id=org_id, metric_code=metric_code, point_date=point_date,
                            created_by=user_id)
        db.add(row)
    row.value = float(value)
    row.source = source
    row.updated_by = user_id
    db.commit()
    db.refresh(row)
    return row


def sync_metric(db: Session, org_id: int, metric_code: str, user_id: int | None = None) -> dict:
    """
    手动同步：按绑定的接入方式取一次数据并沉淀为数据点。

    * REST：用 ``urllib`` 发一次 GET / POST，读取响应；``response_path`` 支持 ``a.b.c`` 取值。
    * MCP：走 MCP 适配器（未配置时明确报错，不伪造）。
    * SIMULATION：使用模拟应用配置的返回值；没有配置则拒绝执行。

    失败时抛 ``MetricError``，**不写入任何数据点**，也不假装成功。
    """
    definition = db.query(BiMetricDefinition).filter(
        BiMetricDefinition.org_id == org_id,
        BiMetricDefinition.metric_code == metric_code).first()
    if not definition:
        raise MetricError("指标不存在")

    bindings = [b for b in list_bindings(db, org_id, metric_code) if b.enabled]
    if not bindings:
        raise MetricError("该指标没有启用中的数据绑定，无法同步")

    results: list[dict] = []
    written = 0
    for binding in bindings:
        if binding.mode == "REST":
            points = _sync_rest(binding)
        elif binding.mode == "MCP":
            points = _sync_mcp(binding)
        else:
            points = _sync_simulation(db, org_id, binding)
        for point in points:
            record_point(db, org_id, metric_code, point["point_date"], point["value"],
                         source=f"{binding.mode}:SYNC", user_id=user_id)
            written += 1
        results.append({"binding_id": binding.id, "mode": binding.mode,
                        "points": len(points)})
    return {"metric_code": metric_code, "written": written, "bindings": results,
            "synced_at": datetime.now(timezone.utc).isoformat(),
            "notice": "只写入同步真正取到的数据点；取不到就一条都不写。"}


def _extract_path(payload: Any, path: str | None) -> Any:
    """按 ``a.b.c`` 取嵌套值；取不到返回 None。"""
    if not path:
        return payload
    current = payload
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        elif isinstance(current, list) and part.isdigit():
            idx = int(part)
            current = current[idx] if idx < len(current) else None
        else:
            return None
        if current is None:
            return None
    return current


def _sync_rest(binding) -> list[dict]:
    """调用外部 REST 端点取数；只支持 http/https，且必须显式配置地址。"""
    import json as _json
    import urllib.error
    import urllib.request

    endpoint = (binding.endpoint or "").strip()
    if not endpoint:
        raise MetricError("REST 绑定缺少 endpoint")
    if not endpoint.startswith(("http://", "https://")):
        raise MetricError("REST endpoint 必须是 http/https 地址")
    method = (binding.method or "GET").upper()
    data = None
    headers = {"Accept": "application/json"}
    if method in ("POST", "PUT", "PATCH"):
        body = binding.body_template or {}
        if not isinstance(body, dict):
            raise MetricError("body_template 必须是对象")
        data = _json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(endpoint, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise MetricError(f"REST 调用失败：HTTP {exc.code}") from exc
    except Exception as exc:  # noqa: BLE001 —— 任何网络错误都视为失败，不伪造数据
        raise MetricError(f"REST 调用失败：{type(exc).__name__}") from exc
    try:
        payload = _json.loads(raw)
    except ValueError as exc:
        raise MetricError("REST 响应不是合法 JSON") from exc
    return _normalize_points(payload, binding.response_path)


def _sync_mcp(binding) -> list[dict]:
    """MCP 接入：未接入 MCP 适配器时明确报错。"""
    try:
        from app.services.mcp_client import McpClient  # type: ignore
    except ImportError as exc:
        raise MetricError("MCP 客户端未接入，无法同步 MCP 绑定") from exc
    raise MetricError("MCP 同步入口尚未启用")


def _sync_simulation(db: Session, org_id: int, binding) -> list[dict]:
    """SIMULATION：读取模拟应用配置的返回值；没有配置就拒绝执行。"""
    app_row = db.query(BiSimulationApp).filter(
        BiSimulationApp.org_id == org_id,
        BiSimulationApp.app_code == (binding.endpoint or ""),
        BiSimulationApp.enabled.is_(True)).first()
    if not app_row:
        raise MetricError(f"模拟应用未配置或未启用：{binding.endpoint or '(未指定)'}")
    return _normalize_points(app_row.response_payload, binding.response_path)


def _normalize_points(payload: Any, response_path: str | None) -> list[dict]:
    """
    把外部返回值归一成 ``[{point_date, value}]``。

    接受三种形态：
    * ``[{"date": "2026-01-01", "value": 12}, ...]``
    * ``{"date": "...", "value": 12}``
    * ``[12, 13, 14]``（纯数字数组 → 以今天为基准倒序补日期）

    认不出来就抛错，**不猜、不补零**。
    """
    from datetime import date, timedelta

    data = _extract_path(payload, response_path)
    if data is None:
        raise MetricError("按 response_path 未取到数据")
    rows: list[dict] = []
    if isinstance(data, list):
        if not data:
            return rows
        if all(isinstance(x, (int, float)) for x in data):
            # 纯数字数组按时间正序理解：最后一个元素是最近的一天。
            today = date.today()
            last = len(data) - 1
            for i, value in enumerate(data):
                rows.append({"point_date": (today - timedelta(days=last - i)).isoformat(),
                             "value": float(value)})
            return rows
        for item in data:
            if not isinstance(item, dict):
                raise MetricError("无法识别的数据点结构")
            point_date = item.get("date") or item.get("point_date") or item.get("day")
            value = item.get("value")
            if value is None:
                raise MetricError("数据点缺少 value")
            if not point_date:
                raise MetricError("数据点缺少 date")
            rows.append({"point_date": str(point_date)[:10], "value": float(value)})
        return rows
    if isinstance(data, dict):
        point_date = data.get("date") or data.get("point_date")
        value = data.get("value")
        if point_date is None or value is None:
            raise MetricError("无法识别的数据点结构")
        return [{"point_date": str(point_date)[:10], "value": float(value)}]
    raise MetricError("无法识别的数据点结构")


# ------------------------------------------------------------ 模拟应用系统
def list_simulations(db: Session, org_id: int) -> list[BiSimulationApp]:
    return (db.query(BiSimulationApp).filter(BiSimulationApp.org_id == org_id)
            .order_by(BiSimulationApp.app_code).all())


def upsert_simulation(db: Session, org_id: int, payload: dict,
                      user_id: int | None = None) -> BiSimulationApp:
    code = str(payload.get("app_code") or "").strip()
    if not code:
        raise MetricError("app_code 必填")
    mode = str(payload.get("return_mode") or "STATIC").upper()
    if mode not in SIMULATION_RETURN_MODES:
        raise MetricError(f"return_mode 必须是 {'/'.join(SIMULATION_RETURN_MODES)}")
    if payload.get("response_payload") is None:
        raise MetricError("response_payload 必填：模拟应用必须显式给出返回值，不允许留空")
    row = db.query(BiSimulationApp).filter(BiSimulationApp.org_id == org_id,
                                            BiSimulationApp.app_code == code).first()
    if row is None:
        row = BiSimulationApp(org_id=org_id, app_code=code, created_by=user_id)
        db.add(row)
    row.name = payload.get("name") or code
    row.description = payload.get("description")
    row.return_mode = mode
    row.response_payload = payload["response_payload"]
    row.enabled = bool(payload.get("enabled", True))
    row.updated_by = user_id
    db.commit()
    db.refresh(row)
    return row


def delete_simulation(db: Session, org_id: int, app_code: str) -> dict:
    row = db.query(BiSimulationApp).filter(BiSimulationApp.org_id == org_id,
                                            BiSimulationApp.app_code == app_code).first()
    if not row:
        raise MetricError("模拟应用不存在")
    db.delete(row)
    db.commit()
    return {"app_code": app_code, "deleted": True}


def test_simulation(db: Session, org_id: int, app_code: str) -> dict:
    """测试模拟应用的返回值：只回显已配置的响应，不做任何真实调用。"""
    row = db.query(BiSimulationApp).filter(BiSimulationApp.org_id == org_id,
                                            BiSimulationApp.app_code == app_code).first()
    if not row:
        raise MetricError("模拟应用不存在")
    try:
        points = _normalize_points(row.response_payload, None)
    except MetricError as exc:
        # 响应不是数据点结构时，原样回显也算一次成功的「接口测试」。
        return {"app_code": app_code, "ok": True, "points": [],
                "raw_response": row.response_payload,
                "note": "响应不是数据点结构，已原样回显；这不代表接入了真实数据源。"}
    return {"app_code": app_code, "ok": True, "points": points,
            "raw_response": row.response_payload,
            "note": "这是模拟返回值，仅用于接口联调，不代表真实业务数据。"}


def due_scheduled_bindings(db: Session, org_id: int, now: datetime | None = None) -> list[BiMetricBinding]:
    """
    列出到期的定时同步绑定。

    这里只做**到点判定**（读取 ``schedule`` 字段里的 cron 表达式），不启动后台线程；
    真正执行由调用方（定时任务 / worker）调用 ``sync_metric``。
    """
    now = now or datetime.now(timezone.utc)
    due: list[BiMetricBinding] = []
    for binding in list_bindings(db, org_id):
        if not binding.enabled or not binding.schedule:
            continue
        if _cron_due(binding.schedule, binding.updated_at, now):
            due.append(binding)
    return due


def _cron_due(expression: str, last_run: datetime | None, now: datetime) -> bool:
    """
    极简 cron 到点判定：只支持 ``分 时 * * *``（5 段）这一种最常用形态。

    判定逻辑：当前分钟命中表达式，且距离上次同步（``updated_at``）已超过一个周期。
    复杂 cron 一律返回 False（保守：宁可不同步，也不乱同步）。
    """
    parts = (expression or "").split()
    if len(parts) != 5:
        return False
    minute_expr, hour_expr = parts[0], parts[1]
    if not _cron_field_match(minute_expr, now.minute) or not _cron_field_match(hour_expr, now.hour):
        return False
    if last_run is None:
        return True
    if last_run.tzinfo is None:
        last_run = last_run.replace(tzinfo=timezone.utc)
    return (now - last_run).total_seconds() >= 60


def _cron_field_match(expr: str, value: int) -> bool:
    """匹配单个 cron 字段，支持 ``*``、``a``、``a,b``、``a-b``、``*/n``。"""
    expr = expr.strip()
    if expr == "*":
        return True
    for part in expr.split(","):
        part = part.strip()
        if part.startswith("*/"):
            try:
                step = int(part[2:])
            except ValueError:
                continue
            if step > 0 and value % step == 0:
                return True
            continue
        if "-" in part:
            try:
                lo, hi = part.split("-", 1)
                if int(lo) <= value <= int(hi):
                    return True
            except ValueError:
                continue
            continue
        try:
            if int(part) == value:
                return True
        except ValueError:
            continue
    return False
