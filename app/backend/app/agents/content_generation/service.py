"""内容创作 Agent 服务：listing、关键词、图文/视频、合规、审核。"""

from sqlalchemy.orm import Session

from app.infrastructure.external.comfyui import ComfyUIClient
from app.infrastructure.llm import get_llm
from app.infrastructure.storage.local import get_storage
from app.models.commerce import Product, ProductSku
from app.models.content import (
    ContentAsset, ContentGenerationResult, ContentGenerationTask, ContentReview, ContentWorkflow,
)
from app.services.audit_service import record_audit

PLATFORM_RULES = {
    "AMAZON": {"max_title": 200, "max_bullets": 5, "forbidden": ["best seller", "#1", "guaranteed cure", "FDA approved"]},
    "SHOPEE": {"max_title": 120, "max_bullets": 4, "forbidden": ["best in the world", "100% guarantee"]},
    "TIKTOK": {"max_title": 100, "max_bullets": 3, "forbidden": ["cure", "miracle", "guaranteed"]},
}
TRADEMARK_RISK_WORDS = ["nike", "adidas", "apple", "disney", "lego", "iphone", "gucci"]


class ContentGenerationService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id
        self.llm = get_llm()
        self.comfy = ComfyUIClient()
        self.storage = get_storage()

    # ---- 辅助函数 ----
    def _product(self, product_id: int) -> Product:
        p = self.db.query(Product).filter(Product.id == product_id,
                                          Product.org_id == self.org_id).first()
        if not p:
            raise ValueError("Product not found in current organization")
        return p

    def _create_task(self, payload: dict, task_type: str, prompt: str | None = None) -> ContentGenerationTask:
        t = ContentGenerationTask(org_id=self.org_id, product_id=payload.get("product_id"),
                                  sku_id=payload.get("sku_id"), task_type=task_type,
                                  platform_code=payload.get("platform_code", "AMAZON"),
                                  language=payload.get("language", "en"), status="RUNNING",
                                  input_params=payload, model_name=self.llm.model,
                                  prompt_template=prompt, created_by=self.user_id)
        self.db.add(t)
        self.db.commit()
        self.db.refresh(t)
        return t

    def _finish(self, task, content: str, structured: dict | None = None, resp: dict | None = None):
        self.db.add(ContentGenerationResult(org_id=self.org_id, task_id=task.id,
                                            result_type=task.task_type, content=content,
                                            structured=structured,
                                            model_name=(resp or {}).get("model"),
                                            provider=(resp or {}).get("provider"),
                                            tokens_used=(resp or {}).get("usage", {}).get("completion_tokens")))
        task.status = "SUCCESS"
        self.db.commit()

    def extract_sales_points(self, product_id: int) -> dict:
        p = self._product(product_id)
        skus = self.db.query(ProductSku).filter(ProductSku.product_id == p.id,
                                                ProductSku.org_id == self.org_id).all()
        resp = self.llm.chat([
            {"role": "system", "content": "你是跨境电商选品文案助手，请提取 3-5 个商品卖点。"},
            {"role": "user", "content": f"商品：{p.name}\n类目：{p.category}\n描述：{p.description}\n"
                                        f"规格：{[s.title for s in skus]}"},
        ], task="sales_points")
        points = [line.strip(" -•\t") for line in resp["content"].splitlines() if line.strip()]
        return {"product_id": p.id, "product_name": p.name, "sales_points": points,
                "provider": resp.get("provider"), "is_mock": resp.get("mock", False),
                "notice": resp.get("notice")}

    # ---- 生成器 ----
    def generate_listing(self, payload: dict, language_hint: str = "") -> dict:
        p = self._product(int(payload["product_id"]))
        platform = (payload.get("platform_code") or "AMAZON").upper()
        language = payload.get("language", "en")
        rules = PLATFORM_RULES.get(platform, PLATFORM_RULES["AMAZON"])
        task = self._create_task(payload, "LISTING")
        hint = ("\n" + language_hint) if language_hint else ""
        resp = self.llm.chat([
            {"role": "system", "content": f"你是 {platform} 平台 Listing 文案专家，输出语言 {language}。"
                                          f"必须包含标题、五点描述与产品描述三部分。{hint}"},
            {"role": "user", "content": f"商品：{p.name}\n类目：{p.category}\n描述：{p.description}\n"
                                        f"标题上限 {rules['max_title']} 字符，要点上限 {rules['max_bullets']} 条"},
        ], task="listing")
        content = resp["content"]
        title_line = next((l for l in content.splitlines() if l.lower().startswith("title")), "")
        title = title_line.split(":", 1)[-1].strip() if ":" in title_line else p.name
        issues = self._check_text(title + "\n" + content, platform)
        self._finish(task, content, {"title": title, "platform": platform, "language": language,
                                     "compliance_issues": issues}, resp)
        return {"task_id": task.id, "title": title, "content": content, "platform": platform,
                "language": language, "compliance_issues": issues,
                "model": resp.get("model"), "is_mock": resp.get("mock", False), "notice": resp.get("notice"),
                "published": False, "note": "生成成功不等于已发布，也不等于合规通过"}

    def generate_keywords(self, payload: dict) -> dict:
        p = self._product(int(payload["product_id"]))
        task = self._create_task(payload, "KEYWORDS")
        resp = self.llm.chat([
            {"role": "system", "content": "生成跨境电商搜索关键词，逗号分隔。"},
            {"role": "user", "content": f"商品：{p.name}，类目：{p.category}"},
        ], task="keywords")
        kws = [k.strip() for k in resp["content"].split(",") if k.strip()]
        self._finish(task, resp["content"], {"keywords": kws}, resp)
        return {"task_id": task.id, "keywords": kws, "is_mock": resp.get("mock", False), "notice": resp.get("notice")}

    def generate_image_prompt(self, payload: dict) -> dict:
        p = self._product(int(payload["product_id"]))
        task = self._create_task(payload, "IMAGE_PROMPT")
        resp = self.llm.chat([
            {"role": "system", "content": "生成电商主图英文提示词。"},
            {"role": "user", "content": f"商品：{p.name}，类目：{p.category}"},
        ], task="image_prompt")
        self._finish(task, resp["content"], {"prompt": resp["content"]}, resp)
        return {"task_id": task.id, "prompt": resp["content"], "is_mock": resp.get("mock", False),
                "notice": resp.get("notice")}

    def generate_image(self, payload: dict) -> dict:
        p = self._product(int(payload["product_id"]))
        prompt = payload.get("prompt") or f"professional product photo of {p.name}, white background, studio lighting"
        workflow = self.db.query(ContentWorkflow).filter(
            ContentWorkflow.org_id == self.org_id, ContentWorkflow.workflow_type == "IMAGE",
            ContentWorkflow.is_active == True).first()  # noqa: E712 —— 忽略与 True/False 的比较告警
        task = self._create_task(payload, "IMAGE", prompt=prompt)
        task.workflow_id = workflow.id if workflow else None
        self.db.commit()

        gen = self.comfy.generate(prompt, workflow.config if workflow else None,
                                 width=int(payload.get("width", 512)), height=int(payload.get("height", 512)),
                                 seed=int(payload.get("seed", 42)))
        if not gen.get("success"):
            task.status = "FAILED"
            task.error_message = gen.get("error")
            self.db.commit()
            return {"task_id": task.id, "status": "FAILED", "error": gen.get("error"),
                    "notice": gen.get("notice")}

        content = gen["image_bytes"]
        # 文件字节进对象存储（MinIO），PostgreSQL 只存元数据。
        from app.infrastructure.storage.service import BUCKET_CONTENT, StorageService
        storage_service = StorageService(self.db)
        obj = storage_service.upload(
            org_id=self.org_id, user_id=self.user_id, bucket=BUCKET_CONTENT,
            filename=f"product_{p.id}_{gen['seed']}.png", data=content,
            content_type="image/png", category="CONTENT_IMAGE",
            metadata={"product_id": p.id, "mode": gen["mode"], "provider": gen["provider"]},
        )
        exists = obj.file_size == len(content) and obj.upload_status == "COMMITTED"
        # `/storage/objects/{id}/content` 需要鉴权且按组织隔离，因此
        # 现有 FileImage 组件可带 bearer token 渲染它。
        storage_path = f"storage/objects/{obj.id}/content"
        asset = ContentAsset(org_id=self.org_id, task_id=task.id, asset_type="IMAGE",
                             file_path=storage_path,
                             file_url=f"/api/v1/storage/objects/{obj.id}/content",
                             mime_type="image/png", file_size=obj.file_size,
                             checksum=obj.file_hash,
                             storage_object_id=obj.id,
                             generation_params={"prompt": prompt, "seed": gen["seed"],
                                                "width": gen["width"], "height": gen["height"],
                                                "mode": gen["mode"], "provider": gen["provider"],
                                                "storage_object_id": obj.id,
                                                "storage_mode": storage_service.adapter.mode},
                             is_real_file=exists, created_by=self.user_id)
        self.db.add(asset)
        self.db.add(ContentGenerationResult(org_id=self.org_id, task_id=task.id, result_type="IMAGE",
                                            content=prompt,
                                            structured={"asset_path": storage_path,
                                                        "storage_object_id": obj.id},
                                            model_name=gen["provider"], provider=gen["provider"]))
        task.status = "SUCCESS" if exists else "FAILED"
        if not exists:
            task.error_message = "GENERATED_FILE_NOT_FOUND"
        self.db.commit()
        self.db.refresh(asset)
        return {"task_id": task.id, "asset_id": asset.id, "status": task.status,
                "file_path": storage_path, "file_url": asset.file_url,
                "storage_object_id": obj.id, "storage_mode": storage_service.adapter.mode,
                "file_size": obj.file_size,
                "checksum": obj.file_hash, "file_exists": exists,
                "mode": gen["mode"], "provider": gen["provider"], "notice": gen.get("notice"),
                "note": "生成成功不等于已发布，也不等于合规通过"}

    def generate_video(self, payload: dict) -> dict:
        """
        视频生成。

        * 存在**启用的 VIDEO 工作流** → 走 ComfyUI 真实路径（提交工作流、等结果、落对象存储）；
        * 否则 → 明确返回 ``VIDEO_PROVIDER_NOT_CONFIGURED``，**不生成任何伪造视频文件**。

        ComfyUI 未连通时，图像路径会退化成「本地占位图」并标注 ``PLACEHOLDER``；
        视频**没有**这种降级 —— 占位图不是视频，冒充短视频只会污染素材库。
        """
        p = self._product(int(payload["product_id"]))
        prompt = (payload.get("prompt") or
                  f"product showcase video of {p.name}, studio lighting, slow rotation")
        workflow = self.db.query(ContentWorkflow).filter(
            ContentWorkflow.org_id == self.org_id,
            ContentWorkflow.workflow_type == "VIDEO",
            ContentWorkflow.is_active == True).first()  # noqa: E712
        task = self._create_task(payload, "VIDEO", prompt=prompt)
        if workflow is None:
            task.status = "FAILED"
            task.error_message = "VIDEO_PROVIDER_NOT_CONFIGURED"
            self.db.commit()
            return {"task_id": task.id, "status": "FAILED",
                    "error": "VIDEO_PROVIDER_NOT_CONFIGURED",
                    "notice": ("视频生成需要配置并启用 ComfyUI 视频工作流（workflow_type=VIDEO）。"
                               "当前没有可用的视频工作流，未生成任何伪造视频文件。"),
                    "comfyui": self.comfy.status()}
        task.workflow_id = workflow.id
        self.db.commit()

        gen = self.comfy.generate_video(prompt, workflow.config or {},
                                         width=int(payload.get("width", 512)),
                                         height=int(payload.get("height", 512)),
                                         seed=int(payload.get("seed", 42)))
        if not gen.get("success"):
            task.status = "FAILED"
            task.error_message = gen.get("error") or "VIDEO_GENERATION_FAILED"
            self.db.commit()
            return {"task_id": task.id, "status": "FAILED", "error": task.error_message,
                    "notice": gen.get("notice") or "视频生成失败，未产生任何素材。",
                    "comfyui": self.comfy.status()}
        return self._persist_video_asset(task, p, gen, prompt)

    def _persist_video_asset(self, task, product, gen: dict, prompt: str) -> dict:
        """把生成好的视频字节写入对象存储并登记素材。"""
        from app.infrastructure.storage.service import BUCKET_CONTENT, StorageService
        storage_service = StorageService(self.db)
        obj = storage_service.upload(
            org_id=self.org_id, user_id=self.user_id, bucket=BUCKET_CONTENT,
            filename=f"product_{product.id}_{gen['seed']}.mp4", data=gen["video_bytes"],
            content_type="video/mp4", category="CONTENT_VIDEO",
            metadata={"product_id": product.id, "mode": gen["mode"],
                      "provider": gen["provider"], "duration": gen.get("duration_seconds")},
        )
        exists = obj.file_size == len(gen["video_bytes"]) and obj.upload_status == "COMMITTED"
        storage_path = f"storage/objects/{obj.id}/content"
        asset = ContentAsset(org_id=self.org_id, task_id=task.id, asset_type="VIDEO",
                             file_path=storage_path,
                             file_url=f"/api/v1/storage/objects/{obj.id}/content",
                             mime_type="video/mp4", file_size=obj.file_size,
                             checksum=obj.file_hash, storage_object_id=obj.id,
                             generation_params={"prompt": prompt, "seed": gen["seed"],
                                                "duration_seconds": gen.get("duration_seconds"),
                                                "mode": gen["mode"], "provider": gen["provider"],
                                                "storage_object_id": obj.id,
                                                "storage_mode": storage_service.adapter.mode},
                             is_real_file=exists, created_by=self.user_id)
        self.db.add(asset)
        self.db.add(ContentGenerationResult(org_id=self.org_id, task_id=task.id,
                                            result_type="VIDEO", content=prompt,
                                            structured={"asset_path": storage_path,
                                                       "storage_object_id": obj.id},
                                            model_name=gen["provider"], provider=gen["provider"]))
        task.status = "SUCCESS" if exists else "FAILED"
        if not exists:
            task.error_message = "GENERATED_FILE_NOT_FOUND"
        self.db.commit()
        self.db.refresh(asset)
        return {"task_id": task.id, "asset_id": asset.id, "status": task.status,
                "file_path": storage_path, "file_url": asset.file_url,
                "storage_object_id": obj.id, "file_size": obj.file_size,
                "checksum": obj.file_hash, "file_exists": exists,
                "mode": gen["mode"], "provider": gen["provider"],
                "duration_seconds": gen.get("duration_seconds"),
                "notice": gen.get("notice"),
                "note": "生成成功不等于已发布，也不等于合规通过"}

    # ---- 合规与审核 ----
    def _check_text(self, text: str, platform: str) -> list[dict]:
        rules = PLATFORM_RULES.get(platform, PLATFORM_RULES["AMAZON"])
        issues = []
        lowered = (text or "").lower()
        for kw in rules["forbidden"]:
            if kw.lower() in lowered:
                issues.append({"type": "PLATFORM_POLICY", "keyword": kw,
                               "message": f"包含 {platform} 平台禁用/高风险表述：{kw}"})
        for kw in TRADEMARK_RISK_WORDS:
            if kw in lowered:
                issues.append({"type": "TRADEMARK", "keyword": kw,
                               "message": f"可能涉及第三方商标：{kw}，需人工确认授权"})
        return issues

    def check_compliance(self, task_id: int) -> dict:
        task = self.db.query(ContentGenerationTask).filter(
            ContentGenerationTask.id == task_id,
            ContentGenerationTask.org_id == self.org_id).first()
        if not task:
            raise ValueError("Task not found in current organization")
        results = self.db.query(ContentGenerationResult).filter(
            ContentGenerationResult.task_id == task_id).all()
        text = "\n".join(r.content or "" for r in results)
        issues = self._check_text(text, task.platform_code or "AMAZON")
        review = ContentReview(org_id=self.org_id, task_id=task.id, review_type="COMPLIANCE",
                               status="PASSED" if not issues else "FAILED", issues=issues,
                               created_by=self.user_id)
        self.db.add(review)
        self.db.commit()
        self.db.refresh(review)
        return {"task_id": task_id, "review_id": review.id, "status": review.status,
                "issues": issues,
                "note": "合规检查为规则引擎初筛，不替代人工审核与法律评估"}

    def human_review(self, task_id: int, decision: str, comment: str = "") -> dict:
        if decision not in ("APPROVED", "REJECTED"):
            raise ValueError("decision must be APPROVED|REJECTED")
        task = self.db.query(ContentGenerationTask).filter(
            ContentGenerationTask.id == task_id, ContentGenerationTask.org_id == self.org_id).first()
        if not task:
            raise ValueError("Task not found in current organization")
        review = ContentReview(org_id=self.org_id, task_id=task_id, review_type="HUMAN",
                               status=decision, reviewer_id=self.user_id, comment=comment,
                               created_by=self.user_id)
        self.db.add(review)
        self.db.commit()
        record_audit(self.db, self.org_id, self.user_id, f"CONTENT_REVIEW_{decision}", "content_task", task_id, comment)
        return {"task_id": task_id, "review_id": review.id, "status": decision,
                "note": "人工审核通过仅代表内容可用，不代表已在平台发布"}

    def list_tasks(self, task_type: str | None = None):
        q = self.db.query(ContentGenerationTask).filter(ContentGenerationTask.org_id == self.org_id)
        if task_type:
            q = q.filter(ContentGenerationTask.task_type == task_type)
        return q.order_by(ContentGenerationTask.id.desc()).limit(100).all()

    def list_assets(self):
        return self.db.query(ContentAsset).filter(
            ContentAsset.org_id == self.org_id).order_by(ContentAsset.id.desc()).limit(100).all()

    def status(self) -> dict:
        return {"llm": self.llm.status(), "comfyui": self.comfy.status()}
