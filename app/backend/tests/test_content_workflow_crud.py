"""CRUD and exact button/API permission tests for ComfyUI workflows.

Domain records in these tests use a private in-memory SQLite database. The
pytest application fixture remains pointed at crossborder_sandbox_pytest; no
production data is read or modified.
"""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.v1.content_generation import (
    WorkflowIn,
    create_workflow,
    delete_workflow,
    update_workflow,
)
from app.core.deps import require_button_permission
from app.models.content import ContentGenerationTask, ContentWorkflow
from app.models.user import (
    Organization,
    Permission,
    Role,
    RolePermission,
    User,
    UserRole,
)


@pytest.fixture()
def workflow_db():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    models = (Organization, User, Role, Permission, UserRole, RolePermission,
              ContentWorkflow, ContentGenerationTask)
    for model in models:
        model.__table__.create(engine)
    db = sessionmaker(bind=engine)()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def _request():
    return SimpleNamespace(state=SimpleNamespace(request_id="workflow-test"))


def _org(db, name, code):
    row = Organization(name=name, code=code)
    db.add(row)
    db.flush()
    return row


def test_workflow_create_update_and_tenant_scope(workflow_db):
    db = workflow_db
    org = _org(db, "Workflow owner", "WF-OWNER")
    other_org = _org(db, "Other tenant", "WF-OTHER")
    owner = SimpleNamespace(org_id=org.id, id=11)
    other_user = SimpleNamespace(org_id=other_org.id, id=22)

    created = create_workflow(
        WorkflowIn(name="  Main image  ", workflow_type="IMAGE",
                   comfyui_workflow_id="  image-v1  ",
                   workflow_url="https://comfy.example.com/workflow/share/abc123",
                   config={"steps": 20}),
        _request(), db, owner,
    )["data"]
    assert created["name"] == "Main image"
    assert created["comfyui_workflow_id"] == "image-v1"
    assert created["workflow_url"] == "https://comfy.example.com/workflow/share/abc123"
    assert created["is_active"] is True

    updated = update_workflow(
        created["id"],
        WorkflowIn(name="Updated image", workflow_type="IMAGE",
                   comfyui_workflow_id="image-v2",
                   workflow_url="http://127.0.0.1:8188/workflow/new-share",
                   config={"steps": 30}, is_active=False),
        _request(), db, owner,
    )["data"]
    assert updated["name"] == "Updated image"
    assert updated["comfyui_workflow_id"] == "image-v2"
    assert updated["workflow_url"] == "http://127.0.0.1:8188/workflow/new-share"
    assert updated["config"] == {"steps": 30}
    assert updated["is_active"] is False
    assert updated["updated_by"] == owner.id

    with pytest.raises(HTTPException) as exc:
        update_workflow(
            created["id"], WorkflowIn(name="Cross-tenant edit"), _request(), db, other_user,
        )
    assert exc.value.status_code == 404


def test_workflow_share_url_must_be_http_or_https():
    with pytest.raises(ValueError, match="完整的 http 或 https URL"):
        WorkflowIn(name="Invalid link", workflow_url="javascript:alert(1)")


def test_delete_blocks_workflows_referenced_by_generation_tasks(workflow_db):
    db = workflow_db
    org = _org(db, "Workflow owner", "WF-DELETE")
    user = SimpleNamespace(org_id=org.id, id=31)
    created = create_workflow(
        WorkflowIn(name="Referenced workflow"), _request(), db, user,
    )["data"]
    task = ContentGenerationTask(org_id=org.id, task_type="IMAGE", workflow_id=created["id"])
    db.add(task)
    db.commit()

    with pytest.raises(HTTPException) as exc:
        delete_workflow(created["id"], _request(), db, user)
    assert exc.value.status_code == 409
    assert "1 条生成任务" in exc.value.detail
    assert db.query(ContentWorkflow).filter_by(id=created["id"]).first() is not None

    db.delete(task)
    db.commit()
    deleted = delete_workflow(created["id"], _request(), db, user)["data"]
    assert deleted == {"id": created["id"], "deleted": True}
    assert db.query(ContentWorkflow).filter_by(id=created["id"]).first() is None


def test_workflow_write_guard_requires_button_and_api_permission(workflow_db):
    db = workflow_db
    org = _org(db, "Permission test", "WF-PERM")
    user = User(org_id=org.id, username="workflow-user", password_hash="not-used")
    role = Role(name="Workflow editor", code="WF_EDITOR", is_system=False)
    db.add_all([user, role])
    db.flush()
    db.add(UserRole(user_id=user.id, role_id=role.id))
    db.commit()

    guard = require_button_permission(
        "button:content_generation_workflows:create_workflow", "content:manage")

    def grant(code):
        permission = db.query(Permission).filter_by(code=code).first()
        if permission is None:
            permission = Permission(code=code, name=code, resource="test", action="test")
            db.add(permission)
            db.flush()
        db.add(RolePermission(role_id=role.id, permission_id=permission.id))
        db.commit()

    # API capability by itself is insufficient.
    grant("content:manage")
    with pytest.raises(HTTPException) as exc:
        guard(user, db)
    assert exc.value.status_code == 403

    # The exact button grant plus its mapped API capability is accepted.
    grant("button:content_generation_workflows:create_workflow")
    assert guard(user, db) is user
