"""按当前代码里的权限/角色/人员名单，**只补差量**地同步 RBAC。

解决「环境重置后从旧备份恢复」的问题：`scripts/rebuild_preview_db.sh` 恢复的是
**较早的快照**，里面没有后来新增的权限码、角色、角色-权限关联和员工账号。
`seed_service.seed_all` 在库非空时会直接跳过（"already seeded"），所以恢复后
需要一个**幂等、只增不删**的补差工具。

与 ``seed_all(force=True)`` 的区别：
* ``force=True`` 会**再建一个组织**并重复插入权限码 → 产生重复组织；
* 本脚本只针对**已存在的组织**补齐缺失项，不新建组织、不删任何东西，
  可重复执行。

用法::

    python -m scripts.reconcile_rbac              # 执行
    python -m scripts.reconcile_rbac --dry-run    # 只打印将要新增的内容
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
from app.services.seed_identity import staff_plan  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="只补差量地同步权限 / 角色 / 人员")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    init_db()
    db = SessionLocal()
    added = {"permissions": [], "roles": [], "role_permissions": 0, "users": [], "user_roles": 0}
    try:
        orgs = db.query(Organization).order_by(Organization.id).all()
        if not orgs:
            print("库里还没有任何组织，请先跑 scripts/seed.py", file=sys.stderr)
            return 1

        # 1) 权限码
        existing_perms = {p.code: p for p in db.query(Permission).all()}
        perms = dict(existing_perms)
        for code, name, resource, action in PERMISSIONS:
            if code in existing_perms:
                continue
            added["permissions"].append(code)
            if not args.dry_run:
                p = Permission(code=code, name=name, resource=resource, action=action)
                db.add(p)
                db.commit()
                db.refresh(p)
                perms[code] = p

        # 2) 角色 + 角色权限绑定（每个组织各一套；SUPER_ADMIN 全库唯一）
        super_role = db.query(Role).filter(Role.code == "SUPER_ADMIN").first()
        for org in orgs:
            for code, cfg in ROLES.items():
                if code == "SUPER_ADMIN" and super_role is not None:
                    role = super_role
                else:
                    role = (db.query(Role)
                            .filter(Role.org_id == org.id, Role.code == code).first())
                    if role is None:
                        added["roles"].append(f"{org.code}:{code}")
                        if args.dry_run:
                            continue
                        role = Role(name=cfg["name"], code=code, is_system=True, org_id=org.id,
                                    description=cfg["name"])
                        db.add(role)
                        db.commit()
                        db.refresh(role)
                if args.dry_run:
                    continue
                bound = {rp.permission_id for rp in db.query(RolePermission)
                         .filter(RolePermission.role_id == role.id).all()}
                for pcode in cfg["perms"]:
                    pid = perms[pcode].id
                    if pid not in bound:
                        db.add(RolePermission(role_id=role.id, permission_id=pid))
                        added["role_permissions"] += 1
                db.commit()

        # 3) 人员：主组织 = 名单里的 primary + 超管；第二组织 = secondary
        plan = staff_plan()
        org_map = {org.code: org for org in orgs}
        primary_org = org_map.get("YUANYE-SCM") or orgs[0]
        secondary_org = next((o for o in orgs if o.id != primary_org.id), None)

        wanted = [(primary_org, plan["super_admin"])]
        wanted += [(primary_org, p) for p in plan["primary"]]
        if secondary_org is not None:
            wanted += [(secondary_org, p) for p in plan["secondary"]]

        for org, person in wanted:
            user = (db.query(User)
                    .filter(User.org_id == org.id, User.username == person["username"]).first())
            if user is None:
                added["users"].append(f"{org.code}:{person['username']}")
                if args.dry_run:
                    continue
                user = User(org_id=org.id, username=person["username"],
                            password_hash=hash_password(person["password"]),
                            display_name=person["display_name"], is_active=True)
                db.add(user)
                db.commit()
                db.refresh(user)
            if args.dry_run:
                continue
            role = (db.query(Role)
                    .filter(Role.code == person["role"]).first())
            if role is None:
                continue
            link = (db.query(UserRole)
                    .filter(UserRole.user_id == user.id, UserRole.role_id == role.id).first())
            if link is None:
                db.add(UserRole(user_id=user.id, role_id=role.id))
                added["user_roles"] += 1
                db.commit()
    finally:
        db.close()

    print("[reconcile] summary:")
    for key, value in added.items():
        if isinstance(value, list):
            print(f"  - {key}: {len(value)}" + (f" -> {value}" if value else ""))
        else:
            print(f"  - {key}: {value}")
    if args.dry_run:
        print("  (dry-run，未写入)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
