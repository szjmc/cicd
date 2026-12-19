"""
统一 Agent 运行时基类（阶段六：由 LangGraph 驱动）。

执行流水线（每个 Agent 无一例外）：

  request → guard(权限/入参) → plan(action → Skill 序列) → route(条件边)
          → Skill 节点 × N (每个节点落 skill_executions) → finalize → 响应
          （失败 → failed 节点，错误码与原因落库）

`execute()` 保留为**兼容入口**：业务逻辑仍在各 service 中，图节点就是 Skill，Agent 不得绕过
服务层或直接拼 SQL。
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.core.deps import get_user_permissions
from app.models.user import User
from app.skills.base import Skill
from app.skills.registry import get_skill


@dataclass
class AgentContext:
    db: Session
    user: User
    org_id: int
    request_id: str = ""
    intent: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def user_id(self) -> int:
        return self.user.id


class AgentExecutionError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


class BaseAgent(ABC):
    agent_id: str = "base"
    agent_name: str = "Base Agent"
    description: str = ""
    input_schema: dict = {}
    output_schema: dict = {}
    required_permission: str | None = None

    def __init__(self):
        self.skill_ids: list[str] = []

    # ---- 契约 ----
    @abstractmethod
    def execute(self, ctx: AgentContext, payload: dict) -> dict: ...

    def validate_input(self, payload: dict) -> None:
        missing = [k for k in self.input_schema.get("required", []) if payload.get(k) in (None, "")]
        if missing:
            raise AgentExecutionError("INVALID_INPUT", f"Missing required fields: {missing}")

    def get_available_skills(self) -> list[str]:
        return list(self.skill_ids)

    # ---- 运行时 ----
    def check_permission(self, ctx: AgentContext) -> None:
        perms = get_user_permissions(ctx.user, ctx.db)
        if "system:admin" in perms:
            return
        if self.required_permission and self.required_permission not in perms:
            raise AgentExecutionError("PERMISSION_DENIED", f"Agent permission required: {self.required_permission}")

    def invoke_skill(self, ctx: AgentContext, skill_id: str, params: dict) -> dict:
        if skill_id not in self.skill_ids:
            raise AgentExecutionError("SKILL_NOT_AVAILABLE", f"Skill {skill_id} is not available to agent {self.agent_id}")
        skill: Skill = get_skill(skill_id)
        if skill is None:
            raise AgentExecutionError("SKILL_NOT_REGISTERED", f"Skill {skill_id} not registered")
        skill.validate_parameters(params)
        skill.check_permission(ctx)
        return skill.execute(ctx, params)

    # ---- LangGraph ----
    def build_graph(self, ctx: AgentContext | None = None):
        """编译本 Agent 的 StateGraph（节点 = 技能，条件路由）。"""
        from app.agents.graph.runtime import AgentGraphRunner
        return AgentGraphRunner(self, ctx)

    def graph_spec(self) -> dict:
        from app.agents.graph.runtime import graph_spec
        return graph_spec(self)

    def run(self, ctx: AgentContext, payload: dict, *, thread_id: str | None = None) -> dict:
        """通过 LangGraph 运行时执行（落库 run / 消息 / 技能执行记录）。"""
        runner = self.build_graph(ctx)
        return runner.run(payload, thread_id=thread_id)

    def describe(self) -> dict:
        from app.agents.graph import plans
        return {
            "agent_id": self.agent_id,
            "agent_name": self.agent_name,
            "description": self.description,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
            "required_permission": self.required_permission,
            "skills": self.get_available_skills(),
            "runtime": "langgraph",
            "graph_version": "lg1",
            "actions": plans.describe_plans(self.agent_id),
        }
