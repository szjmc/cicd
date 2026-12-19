"""Agent 注册表：按 id 查找 Agent 的唯一入口。"""
from app.agents.base import BaseAgent


def get_agents() -> list[BaseAgent]:
    from app.agents.customer_service.agent import CustomerServiceAgent
    from app.agents.dashboard.agent import DashboardAgent
    from app.agents.business_intelligence.agent import BusinessIntelligenceAgent
    from app.agents.product_selection.agent import ProductSelectionAgent
    from app.agents.sales_forecast.agent import SalesForecastAgent
    from app.agents.replenishment.agent import ReplenishmentAgent
    from app.agents.content_generation.agent import ContentGenerationAgent
    return [
        CustomerServiceAgent(), DashboardAgent(), BusinessIntelligenceAgent(),
        ProductSelectionAgent(), SalesForecastAgent(), ReplenishmentAgent(), ContentGenerationAgent(),
    ]


def get_agent(agent_id: str) -> BaseAgent | None:
    for a in get_agents():
        if a.agent_id == agent_id:
            return a
    return None
