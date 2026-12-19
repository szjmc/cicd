"""鉴权相关接口。"""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.deps import get_current_user
from app.infrastructure.database.session import get_db
from app.models.user import User
from app.services import auth_service
from app.services.audit_service import record_audit
from app.utils.response import ok

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)
    org_code: str | None = None


class RefreshRequest(BaseModel):
    refresh_token: str


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str = Field(min_length=8)


@router.post("/login")
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    org_id = None
    if payload.org_code:
        from app.models.user import Organization
        org = db.query(Organization).filter(Organization.code == payload.org_code).first()
        if not org:
            raise HTTPException(status_code=400, detail="组织编码不存在")
        org_id = org.id
    user = auth_service.authenticate(db, payload.username, payload.password, org_id,
                                    ip=request.client.host if request.client else None)
    if not user:
        raise HTTPException(status_code=401, detail="用户名或密码错误，或账号已停用")
    return ok(request, auth_service.build_token_payload(db, user), "登录成功")


@router.post("/refresh")
def refresh(payload: RefreshRequest, request: Request, db: Session = Depends(get_db)):
    data = auth_service.refresh_tokens(db, payload.refresh_token)
    if not data:
        raise HTTPException(status_code=401, detail="Refresh token 无效或已过期")
    return ok(request, data)


@router.post("/logout")
def logout(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    record_audit(db, user.org_id, user.id, "LOGOUT", "user", user.id)
    return ok(request, {"logged_out": True}, "已退出登录")


@router.get("/me")
def me(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return ok(request, {
        "id": user.id, "username": user.username, "display_name": user.display_name,
        "email": user.email, "org_id": user.org_id,
        "roles": auth_service.user_role_codes(db, user),
        "permissions": auth_service.user_permission_codes(db, user),
    })


@router.post("/change-password")
def change_password(payload: ChangePasswordRequest, request: Request,
                    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not auth_service.change_password(db, user, payload.old_password, payload.new_password):
        raise HTTPException(status_code=400, detail="原密码错误")
    return ok(request, {"changed": True}, "密码已修改")
