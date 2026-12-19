"""操作审计流水。"""
from sqlalchemy.orm import Session
from app.models.user import AuditLog


def record_audit(db: Session, org_id: int | None, user_id: int | None, action: str,
                 resource: str | None = None, resource_id: str | None = None,
                 detail: str | None = None, ip: str | None = None, commit: bool = True):
    log = AuditLog(org_id=org_id, user_id=user_id, action=action, resource=resource,
                   resource_id=str(resource_id) if resource_id is not None else None,
                   detail=(detail or "")[:2000], ip_address=ip)
    db.add(log)
    if commit:
        db.commit()
    return log
