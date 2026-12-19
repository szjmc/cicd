"""
运行落库：agent_runs / agent_messages / skill_executions（阶段六）。

记录器管理一条运行行的生命周期：

    start()  → RUNNING  + 用户消息
    plan()   → 描述图计划的系统消息
    skill()  → 每个节点一条 skill_executions
    finish() → SUCCESS/FAILED + 助手消息 + 节点轨迹
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.agent_runtime import AgentMessage, AgentRun, SkillExecution
from app.services.audit_service import record_audit

GRAPH_VERSION = "lg1"
_MAX_RESULT_CHARS = 20000


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _trim(value: Any, limit: int = _MAX_RESULT_CHARS) -> Any:
    """保持 JSON 列有界：超长载荷做摘要，而不是悄悄丢弃。"""
    try:
        text = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return {"_unserializable": str(value)[:500]}
    if len(text) <= limit:
        # 必须回灌成 JSON 原生类型再入库：MySQL 驱动会把 DECIMAL/SUM 结果返回成
        # Decimal、把日期返回成 date/datetime，这些对象 SQLAlchemy 的 JSON 列
        # 无法直接序列化（会抛 "Object of type Decimal is not JSON serializable"）。
        return json.loads(text)
    return {"_truncated": True, "_original_chars": len(text), "_preview": text[:limit]}


class RunRecorder:
    def __init__(self, db: Session, org_id: int, user_id: int | None, run: AgentRun):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.run = run
        self._step = 0
        self._started = time.perf_counter()

    # -------------------------------------------------------------- 生命周期
    @classmethod
    def start(cls, db: Session, org_id: int, user_id: int | None, *, agent_id: str,
              agent_name: str, action: str | None, payload: dict,
              thread_id: str | None = None) -> "RunRecorder":
        run = AgentRun(org_id=org_id, run_no=cls._next_run_no(db, org_id), agent_id=agent_id,
                       agent_name=agent_name, action=action, status="RUNNING",
                       graph_version=GRAPH_VERSION, thread_id=thread_id, user_id=user_id,
                       input_payload=_trim(payload), started_at=_now(), created_by=user_id)
        db.add(run)
        db.commit()
        db.refresh(run)
        recorder = cls(db, org_id, user_id, run)
        recorder.message("user", cls._user_text(action, payload), node="input")
        return recorder

    @staticmethod
    def _next_run_no(db: Session, org_id: int) -> str:
        seq = db.query(AgentRun).filter(AgentRun.org_id == org_id).count() + 1
        return f"AR{_now().strftime('%Y%m%d')}-{seq:05d}"

    @staticmethod
    def _user_text(action: str | None, payload: dict) -> str:
        parts = [f"action={action}"]
        for key in ("question", "content", "query", "text", "description", "sku_id", "product_id",
                    "conversation_id", "model_id", "plan_id", "profile_id", "task_id"):
            if payload.get(key) not in (None, ""):
                parts.append(f"{key}={payload[key]}")
        return " | ".join(parts)

    # ---------------------------------------------------------------- 记录
    def message(self, role: str, content: str, *, node: str | None = None,
                payload: dict | None = None) -> AgentMessage:
        self._step += 1
        row = AgentMessage(org_id=self.org_id, run_id=self.run.id, role=role,
                           content=(content or "")[:8000], node=node, step=self._step,
                           payload=_trim(payload) if payload else None,
                           token_estimate=len(content or ""), created_by=self.user_id)
        self.db.add(row)
        self.db.commit()
        return row

    def skill(self, *, skill_id: str, skill_name: str | None, node: str, params: dict,
              result: Any = None, status: str = "SUCCESS", error: str | None = None,
              duration_ms: float = 0.0, summary: str | None = None) -> SkillExecution:
        row = SkillExecution(org_id=self.org_id, run_id=self.run.id, skill_id=skill_id,
                             skill_name=skill_name, node_name=node, step=self._step + 1,
                             status=status, params=_trim(params), result=_trim(result),
                             result_summary=(summary or "")[:600], error_message=error,
                             duration_ms=round(float(duration_ms), 2), created_by=self.user_id)
        self.db.add(row)
        self.db.commit()
        return row

    def trace(self, node: str) -> None:
        self.run.nodes_executed = list(self.run.nodes_executed or []) + [node]

    # ------------------------------------------------------------------ 关闭
    def finish(self, *, status: str, output: dict | None = None, error: dict | None = None,
               path_taken: list[str] | None = None, requires_approval: bool = False,
               approval_ref: str | None = None) -> AgentRun:
        run = self.run
        run.status = status
        run.output = _trim(output) if output is not None else None
        run.error_code = (error or {}).get("code")
        run.error_message = (error or {}).get("message")
        run.path_taken = path_taken or []
        run.requires_approval = 1 if requires_approval else 0
        run.approval_ref = approval_ref
        run.duration_ms = int((time.perf_counter() - self._started) * 1000)
        run.finished_at = _now()
        if output is not None:
            summary = output.get("summary") or _summarize(output)
            message = self.message("assistant" if status == "SUCCESS" else "tool",
                                   summary, node="finalize", payload=output)
            run.output = _trim({**(output or {}), "message_id": message.id})
        self.db.commit()
        self.db.refresh(run)
        record_audit(self.db, self.org_id, self.user_id, f"AGENT_RUN_{status}",
                     "agent_run", run.id,
                     f"{run.agent_id} action={run.action} ms={run.duration_ms}")
        return run


def _summarize(output: dict) -> str:
    if isinstance(output.get("answer"), str):
        return output["answer"][:2000]
    keys = ", ".join(list(output.keys())[:8])
    return f"Agent 运行完成，输出字段：{keys}"
