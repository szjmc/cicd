"""系统接口：健康检查、组织、用户、角色、权限、审计、Agent、技能、连接器。"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agents.registry import get_agent, get_agents
from app.core.deps import get_current_user, get_user_permissions, require_button_permission, require_permission
from app.core.security import hash_password
from app.infrastructure.database.session import get_db
from app.infrastructure.llm import llm_status
from app.infrastructure.redis.client import get_redis
from app.infrastructure.vector_store import vector_store_status
from app.models.user import AuditLog, Organization, Permission, Role, RolePermission, User, UserRole
from app.services.audit_service import record_audit
from app.services.menu_permission_catalog import (
    expand_api_permissions,
    ui_permission_codes,
)
from app.skills.registry import all_skills
from app.utils.response import model_to_dict, ok, paginated

router = APIRouter(tags=["system"])


@router.get("/health")
def health(request: Request, db: Session = Depends(get_db)):
    db_ok = True
    try:
        db.execute(__import__("sqlalchemy").text("SELECT 1"))
    except Exception:
        db_ok = False
    try:
        client = get_redis()
        redis_ok = bool(client.ping())
    except Exception:
        client, redis_ok = None, False
    # 内存兜底仍然"可用"，但必须让运维看出它不是真 Redis
    redis_backend = "memory" if client is not None and \
        client.__class__.__name__ == "InMemoryRedis" else ("redis" if redis_ok else "down")
    return ok(request, {
        "status": "ok" if db_ok else "degraded",
        "database": db_ok,
        "redis": redis_ok,
        "redis_backend": redis_backend,
        "redis_is_fallback": redis_backend == "memory",
        "llm": llm_status(),
        "vector_store": vector_store_status(),
    })


@router.get("/ready")
def ready(request: Request, db: Session = Depends(get_db)):
    """
    就绪探针：仅在**硬**依赖（数据库）不可用时返回 503。

    软依赖只报告、不致命：outbox 积压或 worker 心跳陈旧必须让运维看得见，
    但不能把 API 从负载均衡里摘掉。

    """
    from fastapi.responses import JSONResponse
    try:
        db.execute(__import__("sqlalchemy").text("SELECT 1"))
    except Exception as exc:  # pragma: no cover —— 覆盖率不统计
        return JSONResponse(status_code=503, content={
            "code": 503, "message": f"database unavailable: {exc}", "data": None,
            "request_id": getattr(request.state, "request_id", None)})
    return ok(request, {"status": "ready", "database": True,
                        **worker_heartbeat(db)})


def worker_heartbeat(db: Session) -> dict:
    """
    由已提交事实推导出的 Outbox/worker 存活状态（不额外建心跳表）。

    ``last_processed_at`` 取最新的 ``outbox_events.processed_at``；``lag_seconds`` 表示
    待处理工作已等待多久。当存在待处理事件、且超过 ``WORKER_STALE_SECONDS`` 未被排空时，
    ``stale`` 变为 true。

    """
    from datetime import datetime, timezone
    from sqlalchemy import func
    from app.core.config import get_settings
    from app.models.outbox import OutboxDeadLetter, OutboxEvent

    try:
        pending = (db.query(func.count(OutboxEvent.id))
                   .filter(OutboxEvent.status.in_(("PENDING", "RETRYING"))).scalar() or 0)
        done = (db.query(func.count(OutboxEvent.id))
                .filter(OutboxEvent.status == "DONE").scalar() or 0)
        dead = (db.query(func.count(OutboxDeadLetter.id)).scalar() or 0)
        last = db.query(func.max(OutboxEvent.processed_at)).scalar()
        oldest_pending = (db.query(func.min(OutboxEvent.created_at))
                          .filter(OutboxEvent.status.in_(("PENDING", "RETRYING"))).scalar())
    except Exception as exc:  # pragma: no cover —— 很旧的库结构上表可能不存在
        return {"worker": {"available": False, "error": str(exc)[:200]}}

    now = datetime.now(timezone.utc)
    threshold = int(getattr(get_settings(), "WORKER_STALE_SECONDS", 120))

    def _secs(dt) -> float | None:
        if dt is None:
            return None
        if dt.tzinfo is None:  # 兼容不带时区的历史时间戳，统一按 UTC 解释
            dt = dt.replace(tzinfo=timezone.utc)
        return round((now - dt).total_seconds(), 1)

    lag = _secs(oldest_pending)
    idle = _secs(last)
    stale = bool(pending and (lag is not None and lag > threshold))
    return {"outbox": {"pending": pending, "done": done, "dead_letter": dead,
                       "last_processed_at": last.isoformat() if last else None,
                       "oldest_pending_seconds": lag},
            "worker": {"available": True, "healthy": not stale, "stale": stale,
                       "seconds_since_last_drain": idle,
                       "threshold_seconds": threshold,
                       "status": ("NO_WORK" if not pending and last else
                                  "STALE" if stale else "OK")}}


@router.get("/organizations")
def list_orgs(request: Request, db: Session = Depends(get_db),
              user: User = Depends(require_permission("system:user:manage"))):
    orgs = db.query(Organization).order_by(Organization.id).all()
    return ok(request, [model_to_dict(o) for o in orgs])


class UserCreate(BaseModel):
    username: str
    password: str = Field(min_length=8)
    display_name: str | None = None
    email: str | None = None
    role_codes: list[str] = []


@router.get("/users")
def list_users(request: Request, page: int = 1, page_size: int = 20,
               db: Session = Depends(get_db),
               user: User = Depends(require_permission("system:user:manage"))):
    q = db.query(User).filter(User.org_id == user.org_id)
    total = q.count()
    rows = q.order_by(User.id).offset((page - 1) * page_size).limit(page_size).all()
    items = []
    for u in rows:
        roles = db.query(Role).join(UserRole, UserRole.role_id == Role.id).filter(
            UserRole.user_id == u.id).all()
        d = model_to_dict(u, ["id", "username", "display_name", "email", "is_active", "last_login_at", "created_at"])
        d["roles"] = [r.code for r in roles]
        items.append(d)
    return paginated(request, items, total, page, page_size)


@router.post("/users")
def create_user(payload: UserCreate, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:system_users:create_user", "system:user:manage"))):
    if db.query(User).filter(User.org_id == user.org_id, User.username == payload.username).first():
        raise HTTPException(status_code=400, detail="同组织内用户名已存在")
    u = User(org_id=user.org_id, username=payload.username, password_hash=hash_password(payload.password),
             display_name=payload.display_name or payload.username, email=payload.email)
    db.add(u)
    db.commit()
    db.refresh(u)
    for code in payload.role_codes:
        role = db.query(Role).filter(Role.code == code, Role.org_id == user.org_id).first()
        if role:
            db.add(UserRole(user_id=u.id, role_id=role.id))
    db.commit()
    return ok(request, {"id": u.id, "username": u.username}, "用户已创建")


@router.patch("/users/{user_id}/status")
def toggle_user(user_id: int, is_active: bool, request: Request, db: Session = Depends(get_db),
                user: User = Depends(require_button_permission("button:system_users:toggle_user", "system:user:manage"))):
    target = db.query(User).filter(User.id == user_id, User.org_id == user.org_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    target.is_active = is_active
    db.commit()
    return ok(request, {"id": target.id, "is_active": target.is_active})


@router.get("/roles")
def list_roles(request: Request, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)):
    roles = db.query(Role).filter(Role.org_id == user.org_id).order_by(Role.id).all()
    out = []
    for r in roles:
        perms = db.query(Permission).join(RolePermission, RolePermission.permission_id == Permission.id).filter(
            RolePermission.role_id == r.id).all()
        out.append({"id": r.id, "code": r.code, "name": r.name, "description": r.description,
                    "permissions": [p.code for p in perms]})
    return ok(request, out)


@router.get("/permissions")
def list_permissions(request: Request, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    perms = db.query(Permission).order_by(Permission.id).all()
    return ok(request, [{"code": p.code, "name": p.name, "resource": p.resource, "action": p.action} for p in perms])


# ---------------- 组织 / 用户角色 / 角色权限 / 外部应用接入（管理面写接口） ----------------
class OrgCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=2, max_length=100)


class OrgPatch(BaseModel):
    name: str | None = None
    is_active: bool | None = None


@router.post("/organizations")
def create_org(payload: OrgCreate, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_permission("system:admin")),
               _button_user: User = Depends(require_button_permission("button:system_organizations:manage_organizations", "system:user:manage"))):
    """新建组织属跨租户操作，仅超级管理员可执行。"""
    if db.query(Organization).filter(Organization.code == payload.code).first():
        raise HTTPException(status_code=400, detail="组织编码已存在")
    org = Organization(name=payload.name, code=payload.code, is_active=True)
    db.add(org)
    db.commit()
    db.refresh(org)
    record_audit(db, user.org_id, user.id, "ORG_CREATE", "organization", org.id,
                 f"{payload.code}/{payload.name}")
    return ok(request, model_to_dict(org), "组织已创建")


@router.patch("/organizations/{org_id}")
def update_org(org_id: int, payload: OrgPatch, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_button_permission("button:system_organizations:manage_organizations", "system:user:manage"))):
    """超管可改任意组织；组织管理员只能改自己所属组织，且不能停用自己所在组织。"""
    target = db.query(Organization).filter(Organization.id == org_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="组织不存在")
    is_super = "system:admin" in get_user_permissions(user, db)
    if not is_super and target.id != user.org_id:
        raise HTTPException(status_code=403, detail="只能维护自己所属的组织")
    if payload.is_active is False and target.id == user.org_id:
        raise HTTPException(status_code=400, detail="不能停用自己所在的组织")
    if payload.name is not None:
        target.name = payload.name
    if payload.is_active is not None:
        target.is_active = payload.is_active
    db.commit()
    db.refresh(target)
    record_audit(db, user.org_id, user.id, "ORG_UPDATE", "organization", target.id,
                 f"name={target.name},is_active={target.is_active}")
    return ok(request, model_to_dict(target), "组织已更新")


class UserRolesIn(BaseModel):
    role_codes: list[str] = []


@router.put("/users/{user_id}/roles")
def set_user_roles(user_id: int, payload: UserRolesIn, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_button_permission("button:system_user_roles:assign_user_roles", "system:user:manage"))):
    target = db.query(User).filter(User.id == user_id, User.org_id == user.org_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    roles = db.query(Role).filter(Role.org_id == user.org_id,
                                  Role.code.in_(payload.role_codes)).all() if payload.role_codes else []
    missing = sorted(set(payload.role_codes) - {r.code for r in roles})
    if missing:
        raise HTTPException(status_code=400, detail=f"角色不存在或不属于本组织: {', '.join(missing)}")
    # 自锁保护：不允许把自己最后的管理能力摘掉
    if target.id == user.id and not any(r.code in ("SUPER_ADMIN", "ORG_ADMIN") for r in roles):
        raise HTTPException(status_code=400, detail="不能移除自己的管理员角色（会导致无法再进入管理页）")
    db.query(UserRole).filter(UserRole.user_id == target.id).delete()
    for r in roles:
        db.add(UserRole(user_id=target.id, role_id=r.id))
    db.commit()
    record_audit(db, user.org_id, user.id, "USER_ROLE_ASSIGN", "user", target.id,
                 f"user={target.username},roles={','.join(sorted(r.code for r in roles))}")
    return ok(request, {"id": target.id, "username": target.username,
                        "roles": sorted(r.code for r in roles)}, "用户角色已更新")


class RolePermissionsIn(BaseModel):
    permission_codes: list[str] = []


@router.put("/roles/{role_id}/permissions")
def set_role_permissions(role_id: int, payload: RolePermissionsIn, request: Request,
                         db: Session = Depends(get_db),
                         user: User = Depends(require_button_permission("button:system_permissions:assign_role_permissions", "system:role:manage"))):
    role = db.query(Role).filter(Role.id == role_id, Role.org_id == user.org_id).first()
    if not role:
        raise HTTPException(status_code=404, detail="角色不存在")
    if role.code == "SUPER_ADMIN":
        raise HTTPException(status_code=400, detail="超级管理员角色权限固定，不可调整")
    requested_codes = set(payload.permission_codes)
    if "system:admin" in requested_codes:
        raise HTTPException(status_code=400, detail="system:admin 为平台保留权限，不可分配给普通角色")
    known_ui_codes = ui_permission_codes()
    invalid_ui_codes = sorted(code for code in requested_codes
                              if code.startswith(("menu:", "button:")) and code not in known_ui_codes)
    if invalid_ui_codes:
        raise HTTPException(status_code=400, detail=f"菜单或按钮权限码不存在: {', '.join(invalid_ui_codes)}")
    # 页面/按钮权限映射到既有 API 权限，服务端展开，避免只分配菜单码却无法调用接口。
    effective_codes = expand_api_permissions(requested_codes)
    perms = db.query(Permission).filter(Permission.code.in_(effective_codes)).all() \
        if effective_codes else []
    missing = sorted(effective_codes - {p.code for p in perms})
    if missing:
        raise HTTPException(status_code=400, detail=f"权限码不存在: {', '.join(missing)}")
    db.query(RolePermission).filter(RolePermission.role_id == role.id).delete()
    for p in perms:
        db.add(RolePermission(role_id=role.id, permission_id=p.id))
    db.commit()
    record_audit(db, user.org_id, user.id, "ROLE_PERMISSION_ASSIGN", "role", role.id,
                 f"role={role.code},count={len(perms)}")
    return ok(request, {"id": role.id, "code": role.code,
                        "permissions": sorted(p.code for p in perms)}, "角色权限已更新")


CONNECTOR_STATUSES = {"NOT_CONFIGURED", "CONFIGURED", "DEGRADED", "DISABLED"}


class ConnectorIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    connector_type: str = Field(min_length=1, max_length=100)
    status: str = "NOT_CONFIGURED"
    config: dict | None = None


class ConnectorPatch(BaseModel):
    name: str | None = None
    status: str | None = None
    config: dict | None = None


@router.post("/connectors")
def create_connector(payload: ConnectorIn, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_button_permission("button:system_connectors:manage_system_connectors", "system:user:manage"))):
    from app.models.task import ExternalConnection
    if payload.status not in CONNECTOR_STATUSES:
        raise HTTPException(status_code=400, detail=f"状态取值非法: {payload.status}")
    dup = db.query(ExternalConnection).filter(
        ExternalConnection.org_id == user.org_id,
        ExternalConnection.connector_type == payload.connector_type).first()
    if dup:
        raise HTTPException(status_code=400, detail="该类型的接入已存在，请直接编辑")
    c = ExternalConnection(org_id=user.org_id, name=payload.name,
                           connector_type=payload.connector_type,
                           status=payload.status, config=payload.config or {})
    db.add(c)
    db.commit()
    db.refresh(c)
    record_audit(db, user.org_id, user.id, "CONNECTOR_CREATE", "connector", c.id,
                 f"{payload.connector_type}/{payload.name}")
    return ok(request, model_to_dict(c), "接入已登记")


@router.patch("/connectors/{connector_id}")
def update_connector(connector_id: int, payload: ConnectorPatch, request: Request,
                     db: Session = Depends(get_db),
                     user: User = Depends(require_button_permission("button:system_connectors:manage_system_connectors", "system:user:manage"))):
    from app.models.task import ExternalConnection
    c = db.query(ExternalConnection).filter(ExternalConnection.id == connector_id,
                                           ExternalConnection.org_id == user.org_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="接入不存在")
    if payload.status is not None:
        if payload.status not in CONNECTOR_STATUSES:
            raise HTTPException(status_code=400, detail=f"状态取值非法: {payload.status}")
        c.status = payload.status
    if payload.name is not None:
        c.name = payload.name
    if payload.config is not None:
        c.config = payload.config
    db.commit()
    db.refresh(c)
    record_audit(db, user.org_id, user.id, "CONNECTOR_UPDATE", "connector", c.id,
                 f"status={c.status}")
    return ok(request, model_to_dict(c), "接入已更新")


@router.delete("/connectors/{connector_id}")
def delete_connector(connector_id: int, request: Request, db: Session = Depends(get_db),
                     user: User = Depends(require_button_permission("button:system_connectors:manage_system_connectors", "system:user:manage"))):
    from app.models.task import ExternalConnection
    c = db.query(ExternalConnection).filter(ExternalConnection.id == connector_id,
                                           ExternalConnection.org_id == user.org_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="接入不存在")
    db.delete(c)
    db.commit()
    record_audit(db, user.org_id, user.id, "CONNECTOR_DELETE", "connector", connector_id,
                 f"{c.connector_type}/{c.name}")
    return ok(request, {"id": connector_id}, "接入已删除")


@router.get("/audit-logs")
def audit_logs(request: Request, page: int = 1, page_size: int = 20, action: str | None = None,
               db: Session = Depends(get_db),
               user: User = Depends(require_permission("system:audit:view"))):
    q = db.query(AuditLog).filter(AuditLog.org_id == user.org_id)
    if action:
        q = q.filter(AuditLog.action == action)
    total = q.count()
    rows = q.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return paginated(request, [model_to_dict(r) for r in rows], total, page, page_size)


@router.get("/agents")
def list_agents(request: Request, user: User = Depends(get_current_user)):
    return ok(request, [a.describe() for a in get_agents()])


@router.get("/agents/{agent_id}")
def agent_detail(agent_id: str, request: Request, user: User = Depends(get_current_user)):
    a = get_agent(agent_id)
    if not a:
        raise HTTPException(status_code=404, detail="Agent not found")
    return ok(request, a.describe())


@router.get("/skills")
def list_skills(request: Request, user: User = Depends(get_current_user)):
    return ok(request, [s.describe() for s in all_skills()])


@router.get("/connectors")
def list_connectors(request: Request, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    from app.models.task import ExternalConnection
    rows = db.query(ExternalConnection).filter(ExternalConnection.org_id == user.org_id).all()
    return ok(request, [model_to_dict(r) for r in rows])


def _storage_status() -> dict:
    """当前存储拓扑：模式 + 两侧连通性 + 实际方言。"""
    from app.infrastructure.database import dual
    info = dual.split_mode()
    return {
        "mode": info["mode"],
        "business": {**info["business"], **dual.ping("business")},
        "analytics": {**info["analytics"], **dual.ping("analytics")},
        "note": ("single = 全部表在一个 PostgreSQL；split = MySQL 业务主库 + PostgreSQL 分析库，"
                 "按 app/infrastructure/database/table_ownership.py 路由"),
    }


@router.get("/service-status")
def service_status(request: Request, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    from app.core.config import get_settings
    s = get_settings()
    from app.agents.content_generation.service import ContentGenerationService  # noqa: F401 —— 导入但未使用（此处为注册副作用）
    from app.infrastructure.external.comfyui import ComfyUIClient
    from app.infrastructure.database.readonly import readonly_status
    from app.infrastructure.storage.service import storage_status
    return ok(request, {
        "llm": llm_status(),
        "vector_store": vector_store_status(),
        "comfyui": ComfyUIClient().status(),
        "storage": storage_status(),
        "readonly_db": readonly_status(),
        "redis": {"url_configured": bool(s.REDIS_URL)},
        "database": {
            "driver": s.DATABASE_URL.split(":")[0].split("+")[0],
            "is_postgres": True,
            "notice": None,
        },
        # 数据库拓扑：单库（全部表在一个 PostgreSQL）/ 双库（MySQL 业务主库 + PG 分析库）。
        # 注意不要叫 storage —— 那个键是对象存储（MinIO）状态，重名家会把对象存储信息盖掉。
        # 只读探针，每次调用各库执行一条 SELECT 1；不可用只报告、不致命。
        "storage_topology": _storage_status(),
        "mock_warning": "标记 is_mock=true 的响应来自 MOCK 适配器，不代表生产 AI 能力",
        **worker_heartbeat(db),
    })


@router.get("/outbox/stats")
def outbox_stats(request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("system:admin"))):
    from app.infrastructure.outbox.worker import stats
    return ok(request, stats(db))


@router.get("/outbox/events")
def outbox_events(request: Request, status_filter: str | None = Query(None, alias="status"),
                  page: int = 1, page_size: int = 20, db: Session = Depends(get_db),
                  user: User = Depends(require_permission("system:admin"))):
    from app.models.outbox import OutboxDeadLetter, OutboxEvent
    query = db.query(OutboxEvent)
    if status_filter:
        query = query.filter(OutboxEvent.status == status_filter)
    total = query.count()
    rows = query.order_by(OutboxEvent.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    dead = db.query(OutboxDeadLetter).count()
    payload = paginated(request, [model_to_dict(r) for r in rows], total, page, page_size)
    # 死信数量以前查了却没用上，页面上只能看到 0/非 0 的猜测；这里如实带出去。
    payload.setdefault("data", {})["dead_letter_total"] = dead
    return payload


@router.post("/outbox/drain")
def outbox_drain(request: Request, limit: int = Query(20, ge=1, le=200),
                 db: Session = Depends(get_db),
                 user: User = Depends(require_permission("system:admin"))):
    """手动排空（方便开发/运维；生产由 worker 进程完成）。"""
    from app.infrastructure.outbox.worker import drain_once
    return ok(request, {"results": drain_once(limit)})
