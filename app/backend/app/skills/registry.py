"""技能注册表 —— 所有技能在此注册，并通过查表调用。"""
from app.skills.base import Skill

_registry: dict[str, Skill] = {}


def register_skill(skill: Skill) -> Skill:
    if skill.skill_id in _registry:
        raise ValueError(f"Duplicate skill id {skill.skill_id}")
    _registry[skill.skill_id] = skill
    return skill


def get_skill(skill_id: str) -> Skill | None:
    _ensure_loaded()
    return _registry.get(skill_id)


def all_skills() -> list[Skill]:
    _ensure_loaded()
    return list(_registry.values())


_loaded = False


def _ensure_loaded():
    global _loaded
    if _loaded:
        return
    _loaded = True
    from app.skills import builtin  # noqa: F401 —— 注册全部内置技能
