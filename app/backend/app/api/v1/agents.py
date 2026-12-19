"""
Agent 运行时 API（阶段六）：通过 LangGraph 执行任意 Agent，并查看运行记录。

路径说明：`/agents` 的轻量列表/详情接口在 `system.py`，本路由只补运行时路径。
它注册在 `system` **之前**，以免 `/agents/runs` 被 `/agents/{agent_id}` 吞掉。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agents.base import AgentContext, AgentExecutionError
from app.agents.registry import get_agent, get_agents
from app.core.deps import get_current_user
from app.infrastructure.database.session import get_db
from app.models.agent_runtime import AgentMessage, AgentRun, SkillExecution
from app.models.user import User
from app.utils.response import ok, paginated

router = APIRouter(prefix="/agents", tags=["Agent runtime"])


class RunIn(BaseModel):
    action: str | None = None
    payload: dict | None = None
    thread_id: str | None = None
    # 允许把业务参数直接平铺在顶层（前端更好用）
    params: dict = Field(default_factory=dict)


def _payload(payload: RunIn) -> dict:
    body: dict = dict(payload.params or {})
    if payload.payload:
        body.update(payload.payload)
    if payload.action:
        body["action"] = payload.action
    return body


@router.get("/graphs")
def graphs(request: Request, user: User = Depends(get_current_user)):
    return ok(request, [a.graph_spec() for a in get_agents()])


@router.get("/runs")
def list_runs(request: Request, page: int = 1, page_size: int = 20, agent_id: str | None = None,
              status: str | None = None, db: Session = Depends(get_db),
              user: User = Depends(get_current_user)):
    query = db.query(AgentRun).filter(AgentRun.org_id == user.org_id)
    if agent_id:
        query = query.filter(AgentRun.agent_id == agent_id)
    if status:
        query = query.filter(AgentRun.status == status)
    total = query.count()
    rows = (query.order_by(AgentRun.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return paginated(request, [_run_dict(r, brief=True) for r in rows], total, page, page_size)


@router.get("/runs/{run_id}")
def run_detail(run_id: int, request: Request, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    run = (db.query(AgentRun)
           .filter(AgentRun.id == run_id, AgentRun.org_id == user.org_id).first())
    if run is None:
        raise HTTPException(status_code=404, detail="运行记录不存在或不属于当前组织")
    messages = (db.query(AgentMessage)
                .filter(AgentMessage.run_id == run.id, AgentMessage.org_id == user.org_id)
                .order_by(AgentMessage.step).all())
    skills = (db.query(SkillExecution)
              .filter(SkillExecution.run_id == run.id, SkillExecution.org_id == user.org_id)
              .order_by(SkillExecution.id).all())
    detail = _run_dict(run)
    detail["messages"] = [{"id": m.id, "role": m.role, "node": m.node, "step": m.step,
                           "content": m.content, "payload": m.payload,
                           "created_at": m.created_at.isoformat() if m.created_at else None}
                          for m in messages]
    detail["skill_executions"] = [{"id": s.id, "skill_id": s.skill_id, "node": s.node_name,
                                   "status": s.status, "params": s.params,
                                   "result_summary": s.result_summary,
                                   "error_message": s.error_message,
                                   "duration_ms": s.duration_ms} for s in skills]
    return ok(request, detail)


@router.get("/{agent_id}/graph")
def agent_graph(agent_id: str, request: Request, user: User = Depends(get_current_user)):
    agent = get_agent(agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail=f"Agent {agent_id} 不存在")
    return ok(request, agent.graph_spec())


@router.get("/{agent_id}/runs")
def agent_runs(agent_id: str, request: Request, page: int = 1, page_size: int = 20,
               db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    query = (db.query(AgentRun)
             .filter(AgentRun.org_id == user.org_id, AgentRun.agent_id == agent_id))
    total = query.count()
    rows = (query.order_by(AgentRun.id.desc())
            .offset((page - 1) * page_size).limit(page_size).all())
    return paginated(request, [_run_dict(r, brief=True) for r in rows], total, page, page_size)


@router.post("/{agent_id}/runs")
def run_agent(agent_id: str, payload: RunIn, request: Request, db: Session = Depends(get_db),
              user: User = Depends(get_current_user)):
    agent = get_agent(agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail=f"Agent {agent_id} 不存在")
    ctx = AgentContext(db=db, user=user, org_id=user.org_id,
                       request_id=getattr(request.state, "request_id", ""))
    try:
        result = agent.run(ctx, _payload(payload), thread_id=payload.thread_id)
    except AgentExecutionError as exc:
        status = 403 if exc.code in ("PERMISSION_DENIED",) else 400
        raise HTTPException(status_code=status, detail=f"{exc.code}: {exc.message}")
    if not result.get("success"):
        error = result.get("error") or {}
        message = f"{error.get('code', 'AGENT_FAILED')}: {error.get('message', '')}"
        status = 403 if error.get("code") == "PERMISSION_DENIED" else 400
        raise HTTPException(status_code=status, detail=message)
    return ok(request, result, "Agent 运行完成（LangGraph）")


def _run_dict(run: AgentRun, brief: bool = False) -> dict:
    base = {
        "id": run.id, "run_no": run.run_no, "agent_id": run.agent_id,
        "agent_name": run.agent_name, "action": run.action, "status": run.status,
        "graph_version": run.graph_version, "thread_id": run.thread_id,
        "user_id": run.user_id, "duration_ms": run.duration_ms,
        "requires_approval": bool(run.requires_approval),
        "nodes_executed": run.nodes_executed or [],
        "path_taken": run.path_taken or [],
        "error_code": run.error_code, "error_message": run.error_message,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }
    if not brief:
        base["input_payload"] = run.input_payload
        base["output"] = run.output
    return base
