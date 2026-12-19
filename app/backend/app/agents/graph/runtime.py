"""
七个 Agent 的 LangGraph 运行时（阶段六）。

图结构（各 Agent 一致，只是节点不同）：

    START → guard ─┬─(ok)──────────→ plan → route ─┬─→ step_0_<skill> ─┐
                   └─(invalid)─────→ failed        ├─→ step_1_<skill> ─┤
                                                   ├─→ …               │
                                                   └─→ finalize → END  │
                             each skill node ──────────────────────────┘ (conditional edge)

* 节点是**技能**（`app.skills.registry`），绝不是裸 service。
* 路由是真正的条件边，读取 ``state["cursor"]`` —— 不是 Python 循环。
* 每次运行写一条 ``agent_runs``、每轮一条 ``agent_messages``、
  每个节点一条 ``skill_executions``。
"""
from __future__ import annotations

import time
from typing import Any, Callable

from langgraph.graph import END, START, StateGraph

from app.agents.graph import plans
from app.agents.graph.persistence import RunRecorder
from app.agents.graph.state import AgentGraphState
from app.skills.registry import get_skill


def node_name(index: int, skill_id: str) -> str:
    return f"step_{index}_{skill_id.replace('.', '_').replace('-', '_')}"


def _summarize_result(result: Any) -> str:
    if not isinstance(result, dict):
        return str(result)[:300]
    bits = []
    for key in ("count", "row_count", "hits", "status", "id", "message_id", "answer",
                "suggested_qty", "is_mock", "found", "total"):
        if key in result and result[key] is not None:
            value = result[key]
            if isinstance(value, list):
                value = f"{len(value)} items"
            bits.append(f"{key}={str(value)[:120]}")
    if not bits:
        bits = [str(k) for k in list(result.keys())[:6]]
    return ", ".join(bits)[:300]


def _positions(agent_id: str) -> list[tuple[int, str]]:
    """本 Agent 任一动作会用到的全部（位置, 技能）组合 —— 每对一个节点。"""
    positions: list[tuple[int, str]] = []
    for action in plans.available_actions(agent_id):
        for index, step in enumerate(plans.plan_for(agent_id, action) or []):
            if (index, step["skill"]) not in positions:
                positions.append((index, step["skill"]))
    return positions


class AgentGraphRunner:
    """持有一张已编译的图，以及围绕它的持久化与护栏。"""

    def __init__(self, agent, ctx=None):
        self.agent = agent
        self.ctx = ctx
        self.recorder: RunRecorder | None = None
        self.positions = _positions(agent.agent_id)
        self.actions = plans.available_actions(agent.agent_id)
        self.graph = self._compile()

    # ----------------------------------------------------------------- 构建
    def _compile(self):
        graph = StateGraph(AgentGraphState)
        graph.add_node("guard", self._guard)
        graph.add_node("plan", self._plan)
        graph.add_node("route", self._route)
        graph.add_node("finalize", self._finalize)
        graph.add_node("failed", self._failed)
        for index, skill_id in self.positions:
            graph.add_node(node_name(index, skill_id), self._make_skill_node(index, skill_id))
        graph.add_edge(START, "guard")
        graph.add_conditional_edges("guard", self._after_guard, {"plan": "plan", "failed": "failed"})
        graph.add_edge("plan", "route")
        mapping = {node_name(i, s): node_name(i, s) for i, s in self.positions}
        mapping["finalize"] = "finalize"
        mapping["failed"] = "failed"
        graph.add_conditional_edges("route", self._next_node, mapping)
        for index, skill_id in self.positions:
            graph.add_edge(node_name(index, skill_id), "route")
        graph.add_edge("finalize", END)
        graph.add_edge("failed", END)
        return graph.compile()

    # ------------------------------------------------------------------ 安全校验
    def _guard(self, state: AgentGraphState) -> dict:
        payload = state.get("payload") or {}
        try:
            self.agent.validate_input(payload)
            self.agent.check_permission(self.ctx)
        except Exception as exc:
            code = getattr(exc, "code", type(exc).__name__)
            return {"status": "FAILED", "trace": state.get("trace", []) + ["guard"],
                    "error": {"code": str(code), "message": str(exc)}}
        return {"status": "RUNNING", "trace": state.get("trace", []) + ["guard"]}

    def _after_guard(self, state: AgentGraphState) -> str:
        return "failed" if state.get("status") == "FAILED" else "plan"

    # ------------------------------------------------------------------- 计划
    def _plan(self, state: AgentGraphState) -> dict:
        payload = state.get("payload") or {}
        action = plans.resolve_action(self.agent.agent_id, payload)
        steps = plans.plan_for(self.agent.agent_id, action)
        if not steps:
            return {"status": "FAILED", "action": action,
                    "trace": state.get("trace", []) + ["plan"],
                    "error": {"code": "UNSUPPORTED_ACTION",
                              "message": (f"Agent {self.agent.agent_id} 不支持 action={action}，"
                                          f"可用：{self.actions}")}}
        self.recorder.message(
            "system", f"计划 action={action}，Skill 节点：{[s['skill'] for s in steps]}",
            node="plan", payload={"action": action, "skills": [s["skill"] for s in steps]})
        return {"status": "RUNNING", "action": action, "steps": steps, "cursor": 0,
                "results": [], "trace": state.get("trace", []) + ["plan"]}

    # ------------------------------------------------------------------ 路由
    def _route(self, state: AgentGraphState) -> dict:
        return {"trace": state.get("trace", []) + ["route"]}

    def _next_node(self, state: AgentGraphState) -> str:
        if state.get("status") == "FAILED":
            return "failed"
        steps = state.get("steps") or []
        cursor = int(state.get("cursor") or 0)
        if cursor >= len(steps):
            return "finalize"
        return node_name(cursor, steps[cursor]["skill"])

    # ------------------------------------------------------------------ 技能
    def _make_skill_node(self, index: int, skill_id: str) -> Callable[[AgentGraphState], dict]:
        node = node_name(index, skill_id)

        def node_fn(state: AgentGraphState) -> dict:
            prior = state.get("results") or []
            payload = state.get("payload") or {}
            step = (state.get("steps") or [])[index]
            started = time.perf_counter()
            params: dict[str, Any] = {}
            try:
                params = step["params"](payload, [r.get("result") for r in prior]) or {}
                params = {k: v for k, v in params.items() if v is not None}
                skill = get_skill(skill_id)
                if skill is None:
                    raise ValueError(f"SKILL_NOT_REGISTERED: {skill_id} 未注册")
                result = self.agent.invoke_skill(self.ctx, skill_id, params)
                duration = (time.perf_counter() - started) * 1000
                self.recorder.skill(skill_id=skill_id, skill_name=skill.skill_name, node=node,
                                    params=params, result=result, duration_ms=duration,
                                    summary=_summarize_result(result))
                self.recorder.message("tool", f"{skill_id} → {_summarize_result(result)}",
                                      node=node)
                return {"cursor": index + 1,
                        "results": prior + [{"skill": skill_id, "node": node,
                                             "params": params, "status": "SUCCESS",
                                             "summary": _summarize_result(result),
                                             "duration_ms": round(duration, 2),
                                             "result": result}],
                        "trace": state.get("trace", []) + [node],
                        "path_taken": state.get("path_taken", []) + [node]}
            except Exception as exc:
                duration = (time.perf_counter() - started) * 1000
                code = str(getattr(exc, "code", "") or type(exc).__name__)
                self.recorder.skill(skill_id=skill_id, skill_name=skill_id, node=node,
                                    params=params, status="FAILED", error=str(exc),
                                    duration_ms=duration)
                return {"status": "FAILED", "cursor": index,
                        "trace": state.get("trace", []) + [node],
                        "error": {"code": code, "message": str(exc), "node": node,
                                  "skill": skill_id}}

        node_fn.__name__ = node
        return node_fn

    # --------------------------------------------------------------- 收尾
    def _finalize(self, state: AgentGraphState) -> dict:
        results = state.get("results") or []
        merged: dict[str, Any] = {}
        for item in results:
            result = item.get("result")
            if isinstance(result, dict):
                merged.update({k: v for k, v in result.items() if k != "_skills_used"})
            elif result is not None:
                merged.setdefault("values", []).append(result)
        action = state.get("action") or ""
        output = {
            "action": action,
            "skills": [item["skill"] for item in results],
            "steps": [{"skill": item["skill"], "node": item["node"],
                       "status": item.get("status", "SUCCESS"),
                       "duration_ms": item["duration_ms"],
                       "params": item.get("params"),
                       "summary": item.get("summary")} for item in results],
            "data": merged,
            "requires_human_confirm": plans.requires_approval(self.agent.agent_id, action),
            "graph": {"nodes_executed": state.get("trace", [])},
        }
        if isinstance(merged.get("answer"), str):
            output["summary"] = merged["answer"][:2000]
        self.recorder.message("system", f"finalize：{len(results)} 个 Skill 节点已完成",
                              node="finalize")
        return {"status": "SUCCESS", "output": output,
                "trace": state.get("trace", []) + ["finalize"],
                "requires_approval": plans.requires_approval(self.agent.agent_id, action)}

    def _failed(self, state: AgentGraphState) -> dict:
        error = state.get("error") or {"code": "AGENT_FAILED", "message": "agent run failed"}
        return {"status": "FAILED", "output": {"error": error},
                "trace": state.get("trace", []) + ["failed"]}

    # -------------------------------------------------------------------- 运行
    def run(self, payload: dict, *, thread_id: str | None = None) -> dict:
        action = plans.resolve_action(self.agent.agent_id, payload or {})
        self.recorder = RunRecorder.start(
            self.ctx.db, self.ctx.org_id, self.ctx.user_id, agent_id=self.agent.agent_id,
            agent_name=self.agent.agent_name, action=action, payload=payload or {},
            thread_id=thread_id)
        initial: AgentGraphState = {
            "payload": payload or {}, "action": action, "steps": [], "cursor": 0, "results": [],
            "trace": [], "path_taken": [], "status": "RUNNING", "error": None, "output": {},
            "requires_approval": False, "messages": [],
        }
        try:
            final_state = self.graph.invoke(initial, {"recursion_limit": 60})
        except Exception as exc:  # 图级失败（例如超出递归上限）
            run = self.recorder.finish(
                status="FAILED", error={"code": "GRAPH_EXECUTION_ERROR", "message": str(exc)},
                path_taken=[])
            return self._response(run, {})
        run = self.recorder.finish(
            status=final_state.get("status", "FAILED"),
            output=final_state.get("output") or {},
            error=final_state.get("error"),
            path_taken=final_state.get("path_taken") or [],
            requires_approval=bool(final_state.get("requires_approval")))
        run.nodes_executed = final_state.get("trace") or []
        self.ctx.db.commit()
        return self._response(run, final_state)

    def _response(self, run, state: AgentGraphState) -> dict:
        output = state.get("output") or {}
        return {
            "run_id": run.id,
            "run_no": run.run_no,
            "agent_id": self.agent.agent_id,
            "agent_name": self.agent.agent_name,
            "action": run.action,
            "status": run.status,
            "graph_version": run.graph_version,
            "nodes_executed": run.nodes_executed or [],
            "skills_used": output.get("skills") or [],
            "steps": output.get("steps") or [],
            "requires_human_confirm": bool(output.get("requires_human_confirm")),
            "duration_ms": run.duration_ms,
            "data": output.get("data") or {},
            "error": state.get("error"),
            "success": run.status == "SUCCESS",
        }


def build_graph(agent, ctx=None):
    """编译（并返回）某个 Agent 的 StateGraph —— 便于测试与检查。"""
    return AgentGraphRunner(agent, ctx)


def graph_spec(agent) -> dict:
    """Agent 图的可序列化描述（供 `/agents/graphs` 使用）。"""
    actions = plans.available_actions(agent.agent_id)
    positions = _positions(agent.agent_id)
    nodes = [{"name": "guard", "type": "control"},
             {"name": "plan", "type": "control"},
             {"name": "route", "type": "control", "kind": "conditional"},
             {"name": "finalize", "type": "control"},
             {"name": "failed", "type": "control"}]
    edges: list[dict] = [
        {"from": "START", "to": "guard"},
        {"from": "guard", "to": "plan", "condition": "status != FAILED"},
        {"from": "guard", "to": "failed", "condition": "status == FAILED"},
        {"from": "plan", "to": "route"},
        {"from": "route", "to": "finalize", "condition": "cursor >= len(steps)"},
        {"from": "route", "to": "failed", "condition": "status == FAILED"},
        {"from": "finalize", "to": "END"},
        {"from": "failed", "to": "END"},
    ]
    for index, skill_id in positions:
        node = node_name(index, skill_id)
        nodes.append({"name": node, "type": "skill", "skill": skill_id, "position": index})
        owners = [a for a in actions
                  if len(plans.plan_for(agent.agent_id, a) or []) > index
                  and plans.plan_for(agent.agent_id, a)[index]["skill"] == skill_id]
        edges.append({"from": "route", "to": node,
                      "condition": f"cursor == {index} and action in {owners}"})
        edges.append({"from": node, "to": "route"})
    return {
        "agent_id": agent.agent_id,
        "agent_name": agent.agent_name,
        "framework": "langgraph",
        "graph_version": "lg1",
        "entry": "guard",
        "terminal": ["finalize", "failed"],
        "nodes": nodes,
        "edges": edges,
        "skills_available": sorted(agent.get_available_skills()),
        "skills_used_in_plans": sorted({s for _, s in positions}),
        "actions": plans.describe_plans(agent.agent_id),
        "approval_actions": sorted(plans.APPROVAL_ACTIONS.get(agent.agent_id, set())),
    }
