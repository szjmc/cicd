"""鉴权依赖：当前用户、组织上下文、RBAC 校验。"""
from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.core.security import decode_token
from app.infrastructure.database.session import get_db
from app.models.user import User, UserRole, RolePermission, Permission


def get_current_user(
    authorization: str = Header(default=""),
    x_app_authorization: str = Header(default=""),
    db: Session = Depends(get_db),
) -> User:
    # Some preview gateways consume the standard Authorization header. The
    # fallback carries the same signed token and undergoes identical validation.
    if x_app_authorization:
        authorization = x_app_authorization
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")
    token = authorization.split(" ", 1)[1].strip()
    payload = decode_token(token)
    if not payload or payload.get("type") != "access":
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    user_id = payload.get("sub")
    user = db.query(User).filter(User.id == int(user_id)).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User not found or inactive")
    return user


def get_current_org_id(user: User = Depends(get_current_user)) -> int:
    """服务端组织上下文。绝不信任前端传来的 org_id。"""
    return user.org_id


def get_user_permissions(user: User, db: Session) -> set[str]:
    role_ids = [ur.role_id for ur in db.query(UserRole).filter(UserRole.user_id == user.id).all()]
    if not role_ids:
        return set()
    perm_ids = [rp.permission_id for rp in db.query(RolePermission).filter(RolePermission.role_id.in_(role_ids)).all()]
    if not perm_ids:
        return set()
    perms = db.query(Permission).filter(Permission.id.in_(perm_ids)).all()
    return {p.code for p in perms}


def require_permission(permission_code: str):
    def checker(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
        perms = get_user_permissions(user, db)
        # SUPER_ADMIN 直接放行
        if "system:admin" in perms:
            return user
        if permission_code not in perms:
            raise HTTPException(status_code=403, detail=f"Permission denied: {permission_code}")
        return user
    return checker


def require_any_permission(codes: list[str]):
    def checker(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
        perms = get_user_permissions(user, db)
        if "system:admin" in perms:
            return user
        if not any(c in perms for c in codes):
            raise HTTPException(status_code=403, detail=f"Permission denied: need one of {codes}")
        return user
    return checker


def require_button_permission(button_code: str, api_permission: str):
    """Require the specific third-level button grant plus its API capability."""
    return require_any_button_api_permission([(button_code, api_permission)])


def require_any_button_permission(button_codes: list[str], api_permission: str):
    """Require the API capability and one of several equivalent UI buttons."""
    return require_any_button_api_permission([(code, api_permission) for code in button_codes])


def require_any_button_api_permission(grants: list[tuple[str, str]]):
    """Require at least one exact button/API pair.

    Useful for a shared endpoint reached from several pages: each approved
    button must be paired with the API capability that its catalog action maps to.
    """
    def checker(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
        perms = get_user_permissions(user, db)
        if "system:admin" in perms:
            return user
        if any(button_code in perms and api_permission in perms
               for button_code, api_permission in grants):
            return user
        pairs = ", ".join(f"{button} + {api}" for button, api in grants)
        raise HTTPException(status_code=403, detail=f"Permission denied: require one of {pairs}")
    return checker
