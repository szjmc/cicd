"""内容创作域。"""
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, JSON, Boolean
from app.models.base import OrgBase, utcnow


class ContentWorkflow(OrgBase):
    __tablename__ = "content_workflows"
    name = Column(String(300), nullable=False)
    workflow_type = Column(String(50), default="IMAGE", nullable=False)  # IMAGE|VIDEO（图片|视频）
    comfyui_workflow_id = Column(String(200), nullable=True)
    workflow_url = Column(String(2048), nullable=True)
    config = Column(JSON, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)


class ContentGenerationTask(OrgBase):
    __tablename__ = "content_generation_tasks"
    product_id = Column(Integer, ForeignKey("products.id"), nullable=True)
    sku_id = Column(Integer, ForeignKey("product_skus.id"), nullable=True)
    task_type = Column(String(50), nullable=False)  # LISTING|TITLE|DESCRIPTION|KEYWORDS|MARKETING|IMAGE_PROMPT|IMAGE|VIDEO|TRANSLATION（listing|标题|描述|关键词|营销文案|绘图提示词|图片|视频|翻译）
    platform_code = Column(String(50), nullable=True)
    language = Column(String(20), default="en", nullable=False)
    status = Column(String(50), default="PENDING", nullable=False)  # PENDING|RUNNING|SUCCESS|FAILED（待执行|执行中|成功|失败）
    input_params = Column(JSON, nullable=True)
    model_name = Column(String(200), nullable=True)
    prompt_template = Column(Text, nullable=True)
    workflow_id = Column(Integer, ForeignKey("content_workflows.id"), nullable=True)
    async_task_id = Column(Integer, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class ContentGenerationResult(OrgBase):
    __tablename__ = "content_generation_results"
    task_id = Column(Integer, ForeignKey("content_generation_tasks.id"), nullable=False, index=True)
    result_type = Column(String(50), nullable=False)
    content = Column(Text, nullable=True)
    structured = Column(JSON, nullable=True)
    model_name = Column(String(200), nullable=True)
    tokens_used = Column(Integer, nullable=True)
    provider = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class ContentAsset(OrgBase):
    __tablename__ = "content_assets"
    task_id = Column(Integer, ForeignKey("content_generation_tasks.id"), nullable=True)
    asset_type = Column(String(50), nullable=False)  # IMAGE|VIDEO|DOCUMENT（图片|视频|文档）
    file_path = Column(String(1000), nullable=False)
    file_url = Column(String(1000), nullable=True)
    mime_type = Column(String(200), nullable=True)
    file_size = Column(Integer, nullable=True)
    checksum = Column(String(200), nullable=True)
    generation_params = Column(JSON, nullable=True)
    is_real_file = Column(Boolean, default=True, nullable=False)
    # 对象存储指针（MinIO）。字节存在 cbh-content 桶，不在 PG 里。
    storage_object_id = Column(Integer, ForeignKey("storage_objects.id"), nullable=True, index=True)


class ContentReview(OrgBase):
    __tablename__ = "content_reviews"
    task_id = Column(Integer, ForeignKey("content_generation_tasks.id"), nullable=False, index=True)
    review_type = Column(String(50), default="COMPLIANCE", nullable=False)
    status = Column(String(50), default="PENDING", nullable=False)  # PENDING|PASSED|FAILED|APPROVED|REJECTED（待审|通过|失败|已批准|已驳回）
    issues = Column(JSON, nullable=True)
    reviewer_id = Column(Integer, nullable=True)
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
