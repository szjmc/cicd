"""
Agent 运行时域（阶段六）：agent_runs / agent_messages / skill_executions。

每次 LangGraph 执行写一条 run、每轮一条 message、每个节点一条 skill_execution，
因此复审者可以完整回放"哪个技能用什么参数跑出了什么结果"。
"""
from sqlalchemy import (Column, DateTime, Float, ForeignKey, Index, Integer, JSON, String,
                        Text)

from app.models.base import OrgBase


class AgentRun(OrgBase):
    __tablename__ = "agent_runs"

    run_no = Column(String(64), nullable=False, index=True)
    agent_id = Column(String(60), nullable=False, index=True)
    agent_name = Column(String(200), nullable=True)
    action = Column(String(60), nullable=True)
    # PENDING|RUNNING|SUCCESS|FAILED|REJECTED（待执行|执行中|成功|失败|已驳回）
    status = Column(String(30), default="RUNNING", nullable=False, index=True)
    graph_version = Column(String(32), default="lg1", nullable=False)
    thread_id = Column(String(64), nullable=True, index=True)   # 归组一个会话
    user_id = Column(Integer, nullable=True)
    input_payload = Column(JSON, nullable=True)
    output = Column(JSON, nullable=True)
    error_code = Column(String(60), nullable=True)
    error_message = Column(Text, nullable=True)
    nodes_executed = Column(JSON, nullable=True)   # 节点名称顺序（图轨迹）
    path_taken = Column(JSON, nullable=True)       # 实际走过的条件边
    requires_approval = Column(Integer, default=0, nullable=False)
    approval_ref = Column(String(120), nullable=True)
    duration_ms = Column(Integer, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_agent_runs_org_agent_status", "org_id", "agent_id", "status"),
    )


class AgentMessage(OrgBase):
    """一次运行中的一轮对话：system / user / assistant / tool。"""

    __tablename__ = "agent_messages"

    run_id = Column(Integer, ForeignKey("agent_runs.id"), nullable=False, index=True)
    role = Column(String(20), nullable=False)     # system|user|assistant|tool（角色枚举）
    content = Column(Text, nullable=False)
    node = Column(String(120), nullable=True)     # 由哪个图节点产生
    step = Column(Integer, default=0, nullable=False)
    payload = Column(JSON, nullable=True)
    token_estimate = Column(Integer, default=0, nullable=False)

    __table_args__ = (
        Index("ix_agent_messages_run_step", "run_id", "step"),
    )


class SkillExecution(OrgBase):
    """一次运行中对某个技能节点的一次调用。"""

    __tablename__ = "skill_executions"

    run_id = Column(Integer, ForeignKey("agent_runs.id"), nullable=False, index=True)
    skill_id = Column(String(100), nullable=False, index=True)
    skill_name = Column(String(200), nullable=True)
    node_name = Column(String(120), nullable=True)
    step = Column(Integer, default=0, nullable=False)
    # SUCCESS|FAILED|SKIPPED（成功|失败|跳过）
    status = Column(String(30), default="SUCCESS", nullable=False)
    params = Column(JSON, nullable=True)
    result = Column(JSON, nullable=True)
    result_summary = Column(String(600), nullable=True)
    error_message = Column(Text, nullable=True)
    duration_ms = Column(Float, default=0.0, nullable=False)

    __table_args__ = (
        Index("ix_skill_executions_org_skill", "org_id", "skill_id"),
    )
