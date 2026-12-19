"""认证与用户管理服务。"""
import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.security import (
    create_access_token, create_refresh_token, decode_token, hash_password, verify_password,
)
from app.models.user import LoginLog, User, UserRole, Role, Permission, RolePermission
from app.services.audit_service import record_audit

logger = logging.getLogger("crossborder")


def authenticate(db: Session, username: str, password: str, org_id: int | None = None, ip: str | None = None):
    q = db.query(User).filter(User.username == username)
    if org_id:
        q = q.filter(User.org_id == org_id)
    # 显式排序：同名账号分布在多个组织时，Postgres 无 ORDER BY 的行序不保证稳定，
    # 曾导致同一账号时而登录到 org1、时而登录到 org2。固定取 id 最小者，
    # 需要指定组织时请传 org_code（登录接口已支持）。
    user = q.order_by(User.id.asc()).first()
    if not user or not user.is_active or not verify_password(password, user.password_hash):
        _write_login_log(db, org_id=user.org_id if user else None,
                         user_id=user.id if user else None,
                         username=username, success=False, ip=ip)
        return None
    user.last_login_at = datetime.now(timezone.utc)
    _write_login_log(db, org_id=user.org_id, user_id=user.id,
                     username=username, success=True, ip=ip)
    db.refresh(user)
    return user


def _write_login_log(db: Session, org_id, user_id, username: str,
                     success: bool, ip: str | None) -> None:
    """写登录日志。

    登录日志是**审计副产品**，不是登录成功的必要条件。数据库在公网隧道上时
    写入可能撞上瞬时断连 —— 那时不应该让「密码校验通过」的登录整个失败。
    所以这里对瞬时连接故障做降级：记警告后继续，审计缺失由日志暴露，
    而不是把用户挡在门外。
    """
    from app.infrastructure.database.resilient_session import is_transient_db_error

    try:
        db.add(LoginLog(org_id=org_id, user_id=user_id, username=username,
                        success=success, ip_address=ip))
        db.commit()
    except Exception as exc:  # noqa: BLE001 —— 审计写入失败不应阻断登录
        if not is_transient_db_error(exc):
            raise
        logger.warning("登录日志写入因瞬时断连失败（不影响登录本身）：%s",
                       str(exc)[:140])
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass


def user_permission_codes(db: Session, user: User) -> list[str]:
    role_ids = [r.role_id for r in db.query(UserRole).filter(UserRole.user_id == user.id).all()]
    if not role_ids:
        return []
    perm_ids = [rp.permission_id for rp in db.query(RolePermission).filter(RolePermission.role_id.in_(role_ids)).all()]
    if not perm_ids:
        return []
    perms = db.query(Permission).filter(Permission.id.in_(perm_ids)).all()
    return sorted({p.code for p in perms})


def user_role_codes(db: Session, user: User) -> list[str]:
    role_ids = [r.role_id for r in db.query(UserRole).filter(UserRole.user_id == user.id).all()]
    if not role_ids:
        return []
    return [r.code for r in db.query(Role).filter(Role.id.in_(role_ids)).all()]


def build_token_payload(db: Session, user: User) -> dict:
    return {
        "access_token": create_access_token(user.id),
        "refresh_token": create_refresh_token(user.id),
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "org_id": user.org_id,
            "email": user.email,
            "roles": user_role_codes(db, user),
            "permissions": user_permission_codes(db, user),
        },
    }


def refresh_tokens(db: Session, refresh_token: str) -> dict | None:
    payload = decode_token(refresh_token)
    if not payload or payload.get("type") != "refresh":
        return None
    user = db.query(User).filter(User.id == int(payload["sub"])).first()
    if not user or not user.is_active:
        return None
    return build_token_payload(db, user)


def change_password(db: Session, user: User, old_password: str, new_password: str) -> bool:
    if not verify_password(old_password, user.password_hash):
        return False
    user.password_hash = hash_password(new_password)
    db.commit()
    record_audit(db, user.org_id, user.id, "PASSWORD_CHANGE", "user", user.id)
    return True
