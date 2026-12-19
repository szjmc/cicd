"""API v1 路由汇总。"""
from fastapi import APIRouter

from app.api.v1 import (
    agents, auth, business_intelligence, commerce, content_generation, cost_control,
    customer_service, duty, env_dynamics, forecasts, knowledge, product_selection,
    fx, rd, replenishment, replenishments, risk_events, sales_forecast, scenarios, storage,
    supplier_quotes, supply, system, tasks, datahub,
)

api_router = APIRouter()
api_router.include_router(auth.router)
# D3 可信度配置 + 统一成本重算（阶段 3）
api_router.include_router(cost_control.router)
# D1 风险事件状态机 / 审批（阶段 3）
api_router.include_router(risk_events.router)
# D2 关税规则与计算（阶段 3）
api_router.include_router(duty.router)
# D4 供应商报价偏离（阶段 3）
api_router.include_router(supplier_quotes.router)
# D5 四情景模拟与情景参数（阶段 3）
api_router.include_router(scenarios.router)
# D6 研发一次性成本摊销（阶段 3）
api_router.include_router(rd.router)
# D7 汇率历史与波动重算（阶段 3）
api_router.include_router(fx.router)
# 阶段六：/agents/runs 必须先于 system 的 /agents/{agent_id} 注册，避免被通配吞掉
api_router.include_router(agents.router)
api_router.include_router(knowledge.router)
api_router.include_router(system.router)
api_router.include_router(supply.router)
api_router.include_router(commerce.router)
api_router.include_router(tasks.router)
api_router.include_router(customer_service.router)
api_router.include_router(business_intelligence.router)
api_router.include_router(product_selection.router)
api_router.include_router(env_dynamics.router)
api_router.include_router(forecasts.router)
api_router.include_router(sales_forecast.router)
api_router.include_router(datahub.router)  # 全球商品数据中心（M8）
api_router.include_router(replenishment.router)
api_router.include_router(replenishments.router)
api_router.include_router(content_generation.router)
api_router.include_router(storage.router)
