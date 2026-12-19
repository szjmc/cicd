"""Shared three-level menu/button permission catalog and safe RBAC backfill."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.models.user import Permission, Role, RolePermission


_CATALOG_PATH = Path(__file__).resolve().parents[3] / "shared" / "menu_permission_catalog.json"
with _CATALOG_PATH.open(encoding="utf-8") as _catalog_file:
    MENU_CATALOG: dict[str, Any] = json.load(_catalog_file)


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def menu_permission_code(path: str) -> str | None:
    """Unique permission for a second-level page; the home dashboard stays login-visible."""
    if path == "/":
        return None
    route_slug = _slug(path.strip("/"))
    return f"menu:{route_slug}:view" if route_slug else None


def button_permission_code(path: str, key: str) -> str:
    route_slug = _slug(path.strip("/"))
    return f"button:{route_slug}:{_slug(key)}"


def pages() -> list[tuple[str, dict[str, Any]]]:
    return [(group["name"], item)
            for group in MENU_CATALOG.get("groups", [])
            for item in group.get("items", [])]


def permission_specs() -> list[tuple[str, str, str, str]]:
    """Permission rows for distinct menu pages and action buttons."""
    rows: list[tuple[str, str, str, str]] = []
    for _, item in pages():
        page_code = menu_permission_code(item["path"])
        if page_code:
            rows.append((page_code, f"{item['title']} - 页面访问", "menu", "view"))
        for action in item.get("actions", []):
            code = button_permission_code(item["path"], action["key"])
            rows.append((code, action["label"], "button", "click"))
    return rows


def ui_permission_codes() -> set[str]:
    return {row[0] for row in permission_specs()}


def mapped_api_permissions() -> set[str]:
    """Legacy API permissions implied by selectable page/button nodes."""
    codes: set[str] = set()
    for _, item in pages():
        if item.get("apiPermission"):
            codes.add(item["apiPermission"])
        codes.update(action["apiPermission"] for action in item.get("actions", [])
                     if action.get("apiPermission"))
    return codes


def ui_codes_for_api_permissions(api_codes: set[str]) -> set[str]:
    """Backfill page/button nodes from a role's pre-tree API permission set."""
    granted: set[str] = set()
    for _, item in pages():
        base = item.get("apiPermission")
        page_code = menu_permission_code(item["path"])
        if base and base in api_codes and page_code:
            granted.add(page_code)
        for action in item.get("actions", []):
            if action.get("apiPermission") in api_codes:
                granted.add(button_permission_code(item["path"], action["key"]))
    return granted


def expand_api_permissions(selected_codes: set[str]) -> set[str]:
    """Selecting a page/button also grants the API permission it controls."""
    expanded = set(selected_codes)
    for _, item in pages():
        page_code = menu_permission_code(item["path"])
        if page_code and page_code in selected_codes and item.get("apiPermission"):
            expanded.add(item["apiPermission"])
        for action in item.get("actions", []):
            if button_permission_code(item["path"], action["key"]) in selected_codes:
                if action.get("apiPermission"):
                    expanded.add(action["apiPermission"])
    return expanded


def ensure_menu_permission_catalog(db: Session) -> None:
    """Create catalog entries and backfill existing roles once, without resetting later edits.

    The immutable SUPER_ADMIN role is used as the migration marker. On the first run,
    old permission codes are translated to menu/page and button codes for every role.
    Thereafter role edits remain authoritative; only missing rows for newly added catalog
    nodes are inserted, and the super-admin role keeps the full catalog.
    """
    specs = permission_specs()
    by_code = {row.code: row for row in db.query(Permission).all()}
    for code, name, resource, action in specs:
        if code not in by_code:
            permission = Permission(code=code, name=name, resource=resource, action=action)
            db.add(permission)
            by_code[code] = permission
    db.flush()

    ui_codes = {code for code, *_ in specs}
    roles = db.query(Role).all()
    role_ids = [role.id for role in roles]
    links = db.query(RolePermission).filter(RolePermission.role_id.in_(role_ids)).all() if role_ids else []
    permission_by_id = {permission.id: permission.code for permission in by_code.values()}
    assigned_by_role: dict[int, set[str]] = {}
    for link in links:
        code = permission_by_id.get(link.permission_id)
        if code:
            assigned_by_role.setdefault(link.role_id, set()).add(code)

    super_roles = [role for role in roles if role.code == "SUPER_ADMIN"]
    migration_done = any(assigned_by_role.get(role.id, set()) & ui_codes for role in super_roles)

    if not migration_done:
        for role in roles:
            current_codes = assigned_by_role.get(role.id, set())
            if role.code == "SUPER_ADMIN":
                desired_ui_codes = ui_codes
            else:
                legacy_codes = {code for code in current_codes if code not in ui_codes}
                desired_ui_codes = ui_codes_for_api_permissions(legacy_codes)
            missing_codes = desired_ui_codes - current_codes
            for code in missing_codes:
                permission = by_code.get(code)
                if permission:
                    db.add(RolePermission(role_id=role.id, permission_id=permission.id))
                    assigned_by_role.setdefault(role.id, set()).add(code)

    # Keep the immutable platform role complete even after catalog additions.
    for role in super_roles:
        current_codes = assigned_by_role.get(role.id, set())
        for code in ui_codes - current_codes:
            permission = by_code.get(code)
            if permission:
                db.add(RolePermission(role_id=role.id, permission_id=permission.id))
    db.commit()
