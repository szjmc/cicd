"""D1–D7 权限与角色增量同步（阶段 2）。

解决的问题（审查报告 F2）：`seed_service.PERMISSIONS` 里原本没有
`product:edit` / `product:approve` 这类码，D1–D7 需要的六类角色也就无从授权，
只有 SUPER_ADMIN 能操作。本脚本**只补差量**：

- 补齐缺失的权限码；
- 为每个已有组织补齐缺失的角色与「角色-权限」关联；
- 为演示组织创建 D1–D7 的演示账号（提交人/审批人分离，带测试数据标记）。

**不删除、不覆盖**任何既有权限/角色/用户，可重复执行。

用法：
    python -m scripts.sync_d1d7_rbac            # 执行
    python -m scripts.sync_d1d7_rbac --dry-run  # 只打印将要新增的内容
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.infrastructure.database.session import SessionLocal, init_db  # noqa: E402
from app.models import (Organization, Permission, Role, RolePermission,  # noqa: E402
                        User, UserRole)
from app.core.security import hash_password  # noqa: E402
from app.services.seed_service import PERMISSIONS, ROLES  # noqa: E402
from app.services.seed_identity import ORG_PRIMARY_CODE, staff_plan  # noqa: E402

#: D1–D7 账号：(用户名, 密码, 角色, 说明)；显示名由 ``seed_identity.display_names()`` 给出
_D1D7_SPEC = [
    ("risk_owner", "risk123456", "RISK_OWNER", "事件审批 + 可信度阈值"),
    ("quote_owner", "quote123456", "PROCUREMENT_OWNER", "报价偏离审核"),
    ("customs_owner", "customs123456", "CUSTOMS_OWNER", "HS 与关税规则"),
    ("finance_owner", "finance123456", "FINANCE_OWNER", "汇率 / 摊销 / 重算"),
    ("selection_owner", "selection123456", "SELECTION_OWNER", "利润评估与情景"),
    ("ops_user", "ops123456", "OPERATIONS", "只读 + 提交线索"),
]
_PLAN_NAMES = {p["username"]: p["display_name"] for p in staff_plan()["primary"]}
D1D7_USERS = [
    (username, pwd, _PLAN_NAMES[username], role_code, note)
    for username, pwd, role_code, note in _D1D7_SPEC
]


def main() -> int:
    parser = argparse.ArgumentParser(description="同步 D1–D7 权限与角色")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    init_db()
    db = SessionLocal()
    added = {"permissions": [], "roles": [], "role_permissions": 0, "users": []}
    try:
        # 1) 权限码
        existing = {p.code: p for p in db.query(Permission).all()}
        for code, name, resource, action in PERMISSIONS:
            if code in existing:
                continue
            added["permissions"].append(code)
            if not args.dry_run:
                p = Permission(code=code, name=name, resource=resource, action=action)
                db.add(p)
                db.flush()
                existing[code] = p
        if not args.dry_run:
            db.commit()

        # 2) 每个组织的角色 + 角色权限
        orgs = db.query(Organization).all()
        for org in orgs:
            roles = {r.code: r for r in db.query(Role).filter(Role.org_id == org.id).all()}
            for code, cfg in ROLES.items():
                # 超级管理员角色只属于主组织：其他组织最高到组织管理员（ORG_ADMIN）
                if code == "SUPER_ADMIN" and org.code != ORG_PRIMARY_CODE:
                    continue
                role = roles.get(code)
                if role is None:
                    added["roles"].append(f"{org.code}:{code}")
                    if args.dry_run:
                        continue
                    role = Role(name=cfg["name"], code=code, is_system=True, org_id=org.id,
                                description=cfg["name"])
                    db.add(role)
                    db.commit()
                    db.refresh(role)
                    roles[code] = role
                linked = {rp.permission_id for rp in
                          db.query(RolePermission).filter(RolePermission.role_id == role.id).all()}
                for pcode in cfg["perms"]:
                    perm = existing.get(pcode)
                    if perm is None or perm.id in linked:
                        continue
                    added["role_permissions"] += 1
                    if not args.dry_run:
                        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
            if not args.dry_run:
                db.commit()

        # 3) 演示账号（只建在演示组织；已存在则跳过）
        demo_org = next((o for o in orgs if o.code == ORG_PRIMARY_CODE), None)
        if demo_org:
            for username, pwd, display, role_code, note in D1D7_USERS:
                exists = db.query(User).filter(User.username == username,
                                               User.org_id == demo_org.id).first()
                if exists:
                    continue
                added["users"].append(f"{username}({note})")
                if args.dry_run:
                    continue
                u = User(org_id=demo_org.id, username=username,
                         password_hash=hash_password(pwd), display_name=display,
                         email=f"{username}@{demo_org.code.lower()}.example")
                db.add(u)
                db.commit()
                db.refresh(u)
                role = db.query(Role).filter(Role.code == role_code,
                                             Role.org_id == demo_org.id).first()
                if role:
                    db.add(UserRole(user_id=u.id, role_id=role.id))
                    db.commit()
    finally:
        db.close()

    print(f"{'[DRY-RUN] ' if args.dry_run else ''}新增权限 {len(added['permissions'])} 个: "
          f"{', '.join(added['permissions']) or '无'}")
    print(f"新增角色 {len(added['roles'])} 个: {', '.join(added['roles']) or '无'}")
    print(f"新增角色权限关联 {added['role_permissions']} 条")
    print(f"新增演示账号 {len(added['users'])} 个: {', '.join(added['users']) or '无'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
