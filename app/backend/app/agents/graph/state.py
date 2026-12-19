"""所有 Agent StateGraph 共享的状态。"""
from __future__ import annotations

from typing import Any, TypedDict


class AgentGraphState(TypedDict, total=False):
    """
    流经图的状态。

    ``steps`` 是计划（要访问的节点），``results`` 累积技能输出，
    ``trace``/``path_taken`` 记录实际执行内容，因此整次运行可审计。

    """

    payload: dict[str, Any]
    action: str
    steps: list[dict[str, Any]]       # [{"node": str, "skill": str, "params": {...}}]（计划步骤结构）
    cursor: int
    results: list[dict[str, Any]]     # [{"skill": str, "node": str, "result": {...}}]（技能执行结果结构）
    trace: list[str]
    path_taken: list[str]
    status: str                       # RUNNING|SUCCESS|FAILED（执行中|成功|失败）
    error: dict[str, Any] | None
    output: dict[str, Any]
    requires_approval: bool
    approval_ref: str | None
    messages: list[dict[str, Any]]    # 已落库的对话轮次（role/content/node）
