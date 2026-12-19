from app.models.user import (
    Organization, User, Role, Permission, UserRole, RolePermission, AuditLog, LoginLog,
)
from app.models.commerce import (
    Platform, Store, Product, ProductSku, Order, OrderItem, InventoryPosition, InventoryTransaction,
)
from app.models.customer import (
    CustomerConversation, CustomerMessage, CustomerProduct, CustomerKnowledgeDocument,
    CustomerTicket, CustomerTicketEvent, CustomerApproval,
)
from app.models.bi import (
    Dashboard, DashboardVersion, DashboardCard, BiConversation, BiConversationTurn,
    BiQueryLog, BiMetricDefinition, BiMetricBinding, BiMetricPoint, BiSimulationApp,
    BiTrainedSql,
)
from app.models.selection import (
    ProductResearchProfile, ProductResearchSource, ProductWeeklyFact, ProductSelectionResult,
    ProductReview, ProductTestDecision,
)
from app.models.selection_pipeline import (
    SelectionRun, SelectionItem, SelectionSnapshot, SelectionOffer, SelectionCostModel,
    SelectionRiskCheck, SelectionDecision, SelectionQuestion,
)
from app.models.env_dynamics import (
    EnvSource, EnvDocument, EnvEvent, CostParameter, CostParameterVersion,
    ParamChangeRequest, RecalcTask, ScenarioRun, StrategyProfile,
)
# D1–D7 动态成本与风险决策规则（阶段 2）：与上面 env_dynamics 并存，见 app/models/d1d7.py
from app.models.d1d7 import (
    EnvEventSource, EnvEventVersion, EnvEventApproval,
    DutyRule, ProductCustomsProfile, DutyCalculation, CredibilityRule,
    SupplierQuoteHistory, SupplierQuoteReview, ScenarioProfile,
    RdProject, ProductRdCostItem, ProductAmortizationRecord,
    ExchangeRateHistory, ProductCostSnapshot, ProductProfitSnapshot,
)
from app.models.forecast import (
    ForecastModelDefinition, DemandProfile, ForecastRun, ForecastResult, ForecastEvaluation,
    ForecastTask, ForecastModelVersion, ForecastBacktestRun, ForecastFeature,
)
from app.models.replenishment import (
    ReplenishmentRule, ReplenishmentTask, ReplenishmentItem, ReplenishmentApproval,
    ReplenishmentSnapshot,
    ReplenishmentCostCard, ReplenishmentPlan, ReplenishmentEvent, PurchaseOrder,
    InboundInspection, ShipmentRecord,
)
from app.models.content import (
    ContentWorkflow, ContentGenerationTask, ContentGenerationResult, ContentAsset, ContentReview,
)
from app.models.task import AsyncTask, TaskLog, FileRecord, ExternalConnection, ExternalSyncLog
from app.models.storage import (
    StorageObject, StorageUploadTask, StorageAccessLog, StorageObjectAlias,
)
from app.models.outbox import OutboxEvent, OutboxDeadLetter
from app.models.knowledge import (
    KnowledgeBase, KnowledgeDocument, KnowledgeChunk, VectorEmbedding,
)
from app.models.agent_runtime import AgentRun, AgentMessage, SkillExecution
from app.models.supply import (
    Warehouse, Supplier, SupplierSku, PurchaseOrderItem, InboundRecord,
    OrderSyncLog, SkuDailySales,
)

__all__ = [
    "Organization", "User", "Role", "Permission", "UserRole", "RolePermission", "AuditLog", "LoginLog",
    "Platform", "Store", "Product", "ProductSku", "Order", "OrderItem", "InventoryPosition", "InventoryTransaction",
    "CustomerConversation", "CustomerMessage", "CustomerProduct", "CustomerKnowledgeDocument",
    "CustomerTicket", "CustomerTicketEvent", "CustomerApproval",
    "Dashboard", "DashboardVersion", "DashboardCard", "BiConversation", "BiConversationTurn",
    "BiQueryLog", "BiMetricDefinition",
    "ProductResearchProfile", "ProductResearchSource", "ProductWeeklyFact", "ProductSelectionResult",
    "ProductReview", "ProductTestDecision",
    "SelectionRun", "SelectionItem", "SelectionSnapshot", "SelectionOffer", "SelectionCostModel",
    "SelectionRiskCheck", "SelectionDecision", "SelectionQuestion",
    "ForecastModelDefinition", "DemandProfile", "ForecastRun", "ForecastResult", "ForecastEvaluation",
    "ReplenishmentCostCard", "ReplenishmentPlan", "ReplenishmentEvent", "PurchaseOrder",
    "InboundInspection", "ShipmentRecord",
    "ContentWorkflow", "ContentGenerationTask", "ContentGenerationResult", "ContentAsset", "ContentReview",
    "AsyncTask", "TaskLog", "FileRecord", "ExternalConnection", "ExternalSyncLog",
    "StorageObject", "StorageUploadTask", "StorageAccessLog", "StorageObjectAlias",
    "OutboxEvent", "OutboxDeadLetter",
    "Warehouse", "Supplier", "SupplierSku", "PurchaseOrderItem", "InboundRecord",
    "OrderSyncLog", "SkuDailySales",
    # D1–D7
    "EnvEventSource", "EnvEventVersion", "EnvEventApproval",
    "DutyRule", "ProductCustomsProfile", "DutyCalculation", "CredibilityRule",
    "SupplierQuoteHistory", "SupplierQuoteReview", "ScenarioProfile",
    "RdProject", "ProductRdCostItem", "ProductAmortizationRecord",
    "ExchangeRateHistory", "ProductCostSnapshot", "ProductProfitSnapshot",
]

# 规格命名别名（D-1）：`skus` 物理上是 `product_skus`；由数据库视图对外暴露
# 规格名与本别名都是新代码应当导入的对象。
Sku = ProductSku
from app.models.datahub import (
    DataPool, DataRegion, DataCountry, DataPlatform, DataSource,
    DataConnector, SyncTask, CrawlTask, CrawlRecord,
    Dataset, DatasetVersion, ImportTask, ImportMapping, ImportError,
    RawDataAsset, StdRecord, UnifiedProduct,
    DataQualityReport, ProductIdentity, ProductSourceMapping, DataLineage, DataPermission,
)
from app.models.datahub_pg import (
    DhProductAnalysis, DhPriceHistory, DhSalesObservation, DhReviewInsight,
    DhTrendSignal, DhMarketSnapshot, DhRdOpportunity,
)
