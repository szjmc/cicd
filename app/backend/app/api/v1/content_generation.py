"""M7 商品内容创作 Agent API."""
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agents.content_generation.service import ContentGenerationService
from app.core.deps import require_button_permission, require_permission
from app.infrastructure.database.session import get_db
from app.models.content import ContentGenerationTask, ContentReview, ContentWorkflow
from app.models.user import User
from app.services import task_center
from app.utils.response import model_to_dict, ok

router = APIRouter(prefix="/content-generation", tags=["M7-content-generation"])


class GenIn(BaseModel):
    product_id: int
    sku_id: int | None = None
    platform_code: str = "AMAZON"
    language: str = "en"


class ImageGenIn(GenIn):
    prompt: str | None = None
    width: int = 512
    height: int = 512
    seed: int = 42


class MultiLangIn(GenIn):
    """多语言批量生成：可给 languages（语言码）或 markets（市场码）。"""
    languages: list[str] | None = None
    markets: list[str] | None = None


class TranslateIn(BaseModel):
    text: str
    languages: list[str] | None = None
    markets: list[str] | None = None
    platform_code: str = "AMAZON"


class ReviewIn(BaseModel):
    decision: str
    comment: str = ""


class WorkflowIn(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    workflow_type: Literal["IMAGE", "VIDEO"] = "IMAGE"
    comfyui_workflow_id: str | None = Field(default=None, max_length=200)
    workflow_url: str | None = Field(default=None, max_length=2048)
    config: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("名称不能为空")
        return value

    @field_validator("comfyui_workflow_id")
    @classmethod
    def normalize_workflow_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None

    @field_validator("workflow_url")
    @classmethod
    def validate_workflow_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("工作流分享链接必须是完整的 http 或 https URL")
        if parsed.username or parsed.password:
            raise ValueError("工作流分享链接不能包含账号或密码")
        return value


@router.get("/status")
def status(request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_permission("content:manage"))):
    return ok(request, ContentGenerationService(db, user.org_id, user.id).status())


@router.post("/sales-points")
def sales_points(payload: GenIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("content:manage"))):
    svc = ContentGenerationService(db, user.org_id, user.id)
    try:
        return ok(request, svc.extract_sales_points(payload.product_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/listing")
def listing(payload: GenIn, request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_permission("content:manage"))):
    svc = ContentGenerationService(db, user.org_id, user.id)
    try:
        return ok(request, svc.generate_listing(payload.model_dump()), "Listing 已生成（待合规检查与人工审核）")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/listing/multi-language")
def listing_multi_language(payload: MultiLangIn, request: Request, db: Session = Depends(get_db),
                           user: User = Depends(require_permission("content:manage"))):
    """
    一次生成多语言 Listing。

    每种语言独立生成、独立合规检查、独立留痕；单个语言失败不影响其它语言。
    """
    from app.agents.content_generation.multilang import (
        MultiLanguageError, generate_multi_language_listing,
    )
    try:
        result = generate_multi_language_listing(
            db, user.org_id, user.id, payload.model_dump(exclude_none=True))
    except MultiLanguageError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(request, result, f"已生成 {result['succeeded']} 种语言文案"
                               f"{'，' + str(result['failed']) + ' 种失败' if result['failed'] else ''}")


@router.post("/translate")
def translate(payload: TranslateIn, request: Request, db: Session = Depends(get_db),
              user: User = Depends(require_permission("content:manage"))):
    """把既有文案翻译成多语言（保留原文用于追溯）。"""
    from app.agents.content_generation.multilang import (
        MultiLanguageError, translate_content,
    )
    try:
        result = translate_content(db, user.org_id, user.id, payload.model_dump(exclude_none=True))
    except MultiLanguageError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ok(request, result)


@router.get("/languages")
def languages(request: Request, user: User = Depends(require_permission("content:manage"))):
    """列出支持的语言与默认市场映射。"""
    from app.agents.content_generation.multilang import (
        DEFAULT_MARKET_LANGUAGES, SUPPORTED_LANGUAGES,
    )
    return ok(request, {"languages": SUPPORTED_LANGUAGES,
                        "market_languages": DEFAULT_MARKET_LANGUAGES})


@router.post("/keywords")
def keywords(payload: GenIn, request: Request, db: Session = Depends(get_db),
             user: User = Depends(require_permission("content:manage"))):
    svc = ContentGenerationService(db, user.org_id, user.id)
    try:
        return ok(request, svc.generate_keywords(payload.model_dump()))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/image-prompt")
def image_prompt(payload: GenIn, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_permission("content:manage"))):
    svc = ContentGenerationService(db, user.org_id, user.id)
    try:
        return ok(request, svc.generate_image_prompt(payload.model_dump()))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/image")
def image(payload: ImageGenIn, request: Request, db: Session = Depends(get_db),
          user: User = Depends(require_permission("content:manage"))):
    svc = ContentGenerationService(db, user.org_id, user.id)
    try:
        return ok(request, svc.generate_image(payload.model_dump()), "图片生成任务已完成")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/video")
def video(payload: GenIn, request: Request, db: Session = Depends(get_db),
          user: User = Depends(require_permission("content:manage"))):
    svc = ContentGenerationService(db, user.org_id, user.id)
    try:
        return ok(request, svc.generate_video(payload.model_dump()), "视频服务未配置")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/tasks")
def tasks(request: Request, task_type: str | None = None, db: Session = Depends(get_db),
          user: User = Depends(require_permission("content:manage"))):
    svc = ContentGenerationService(db, user.org_id, user.id)
    return ok(request, [model_to_dict(t) for t in svc.list_tasks(task_type)])


@router.get("/assets")
def assets(request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_permission("content:manage"))):
    svc = ContentGenerationService(db, user.org_id, user.id)
    return ok(request, [model_to_dict(a) for a in svc.list_assets()])


@router.post("/tasks/{task_id}/compliance")
def compliance(task_id: int, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_permission("content:manage"))):
    svc = ContentGenerationService(db, user.org_id, user.id)
    try:
        return ok(request, svc.check_compliance(task_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/tasks/{task_id}/review")
def review(task_id: int, payload: ReviewIn, request: Request, db: Session = Depends(get_db),
           user: User = Depends(require_permission("content:review"))):
    svc = ContentGenerationService(db, user.org_id, user.id)
    try:
        return ok(request, svc.human_review(task_id, payload.decision, payload.comment))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/reviews")
def reviews(request: Request, db: Session = Depends(get_db),
            user: User = Depends(require_permission("content:review"))):
    rows = db.query(ContentReview).filter(ContentReview.org_id == user.org_id).order_by(
        ContentReview.id.desc()).limit(100).all()
    return ok(request, [model_to_dict(r) for r in rows])


@router.get("/workflows")
def workflows(request: Request, db: Session = Depends(get_db),
              user: User = Depends(require_permission("content:manage"))):
    rows = db.query(ContentWorkflow).filter(ContentWorkflow.org_id == user.org_id).all()
    return ok(request, [model_to_dict(w) for w in rows])


@router.post("/workflows")
def create_workflow(payload: WorkflowIn, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_button_permission(
                        "button:content_generation_workflows:create_workflow", "content:manage"))):
    w = ContentWorkflow(org_id=user.org_id, created_by=user.id, **payload.model_dump())
    db.add(w)
    db.commit()
    db.refresh(w)
    return ok(request, model_to_dict(w), "工作流已注册")


@router.put("/workflows/{workflow_id}")
def update_workflow(workflow_id: int, payload: WorkflowIn, request: Request,
                    db: Session = Depends(get_db),
                    user: User = Depends(require_button_permission(
                        "button:content_generation_workflows:update_workflow", "content:manage"))):
    workflow = db.query(ContentWorkflow).filter(
        ContentWorkflow.id == workflow_id,
        ContentWorkflow.org_id == user.org_id,
    ).first()
    if not workflow:
        raise HTTPException(status_code=404, detail="工作流不存在")

    for field, value in payload.model_dump().items():
        setattr(workflow, field, value)
    workflow.updated_by = user.id
    db.commit()
    db.refresh(workflow)
    return ok(request, model_to_dict(workflow), "工作流已更新")


@router.delete("/workflows/{workflow_id}")
def delete_workflow(workflow_id: int, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_button_permission(
                        "button:content_generation_workflows:delete_workflow", "content:manage"))):
    workflow = db.query(ContentWorkflow).filter(
        ContentWorkflow.id == workflow_id,
        ContentWorkflow.org_id == user.org_id,
    ).first()
    if not workflow:
        raise HTTPException(status_code=404, detail="工作流不存在")

    task_count = db.query(ContentGenerationTask).filter(
        ContentGenerationTask.workflow_id == workflow_id,
    ).count()
    if task_count:
        raise HTTPException(
            status_code=409,
            detail=f"该工作流已被 {task_count} 条生成任务引用，为保留历史关联不能删除；可编辑并停用。",
        )

    db.delete(workflow)
    try:
        db.commit()
    except IntegrityError:
        # 处理统计引用数后并发创建任务的竞态；数据库外键仍是最终保护。
        db.rollback()
        raise HTTPException(status_code=409, detail="该工作流已关联生成任务，不能删除。")
    return ok(request, {"id": workflow_id, "deleted": True}, "工作流已删除")


@router.post("/tasks/async")
def async_generate(payload: dict, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_permission("content:manage"))):
    t = task_center.create_task(db, user.org_id, user.id, "CONTENT_GENERATION",
                                f"内容生成 {payload.get('kind')}", payload)
    task_center.run_task_async(t.id)
    return ok(request, {"task_id": t.id}, "内容生成任务已进入后台队列")
