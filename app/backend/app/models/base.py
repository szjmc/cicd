"""带 org_id 与审计字段的基础模型 mixin。"""
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, DateTime, ForeignKey
from app.infrastructure.database.session import Base


def utcnow():
    return datetime.now(timezone.utc)


class OrgBase(Base):
    __abstract__ = True
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    org_id = Column(Integer, ForeignKey("organizations.id"), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
    created_by = Column(Integer, nullable=True)
    updated_by = Column(Integer, nullable=True)
