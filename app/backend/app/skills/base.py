"""统一 Skill 基类。"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class SkillParameter:
    name: str
    type: str
    required: bool = False
    description: str = ""
    default: Any = None


class Skill(ABC):
    skill_id: str = "base.skill"
    skill_name: str = "Base Skill"
    description: str = ""
    parameters: list[SkillParameter] = []
    required_permissions: list[str] = []

    def validate_parameters(self, params: dict) -> None:
        missing = [p.name for p in self.parameters if p.required and params.get(p.name) in (None, "")]
        if missing:
            raise ValueError(f"Skill {self.skill_id} missing parameters: {missing}")

    def check_permission(self, ctx) -> None:
        from app.core.deps import get_user_permissions
        perms = get_user_permissions(ctx.user, ctx.db)
        if "system:admin" in perms:
            return
        if self.required_permissions and not any(p in perms for p in self.required_permissions):
            raise PermissionError(f"Skill {self.skill_id} requires one of {self.required_permissions}")

    @abstractmethod
    def execute(self, ctx, params: dict) -> dict: ...

    def describe(self) -> dict:
        return {
            "skill_id": self.skill_id,
            "skill_name": self.skill_name,
            "description": self.description,
            "parameters": [p.__dict__ for p in self.parameters],
            "required_permissions": self.required_permissions,
        }
