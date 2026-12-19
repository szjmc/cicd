"""驾驶舱构建服务（复用 BI 只读查询基座）。"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.agents.business_intelligence.bi_dao import BiDAO
from app.algorithms.dashboard.summary import summarize_card
from app.models.bi import Dashboard, DashboardCard, DashboardVersion

CARD_TYPES = {
    "sales_amount": "销售额统计卡",
    "order_count": "订单数量卡",
    "product_sales": "商品销量卡",
    "inventory_stat": "库存统计卡",
    "profit_analysis": "利润分析卡",
    "sales_trend": "销售趋势图",
    "platform_compare": "平台销售对比图",
    "product_rank": "商品排名图",
    "low_stock_table": "库存预警表",
    "sales_detail_table": "销售明细表",
}


def _range(days: int) -> tuple[str, str]:
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return (today - timedelta(days=days - 1)).strftime("%Y-%m-%d %H:%M:%S"), (today + timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")


CARD_SQL = {
    "sales_amount": ("SELECT o.currency AS currency, ROUND(CAST(SUM(o.total_amount) AS DECIMAL(18,2)), 2) AS value "
                     "FROM orders o WHERE o.org_id = :org_id AND o.ordered_at >= '{s}' AND o.ordered_at < '{e}' "
                     "AND o.status = 'PAID' GROUP BY o.currency"),
    "order_count": ("SELECT COUNT(o.id) AS value FROM orders o WHERE o.org_id = :org_id "
                    "AND o.ordered_at >= '{s}' AND o.ordered_at < '{e}'"),
    "product_sales": ("SELECT pr.name AS name, SUM(oi.quantity) AS value FROM order_items oi "
                      "JOIN orders o ON o.id = oi.order_id JOIN products pr ON pr.id = oi.product_id "
                      "WHERE oi.org_id = :org_id AND o.ordered_at >= '{s}' AND o.ordered_at < '{e}' "
                      "GROUP BY pr.name ORDER BY value DESC LIMIT 5"),
    "inventory_stat": ("SELECT SUM(ip.on_hand) AS on_hand, SUM(ip.in_transit) AS in_transit, "
                       "SUM(ip.committed) AS committed FROM inventory_positions ip WHERE ip.org_id = :org_id"),
    "profit_analysis": ("SELECT pr.name AS name, ROUND(CAST(SUM(oi.quantity*(oi.unit_price-COALESCE(oi.cost_price,0))) AS DECIMAL(18,2)), 2) AS value, "
                        "o.currency AS currency FROM order_items oi JOIN orders o ON o.id = oi.order_id "
                        "JOIN products pr ON pr.id = oi.product_id WHERE oi.org_id = :org_id "
                        "AND o.ordered_at >= '{s}' AND o.ordered_at < '{e}' GROUP BY pr.name, o.currency "
                        "ORDER BY value ASC LIMIT 5"),
    "sales_trend": ("SELECT DATE(o.ordered_at) AS d, ROUND(CAST(SUM(o.total_amount) AS DECIMAL(18,2)), 2) AS value FROM orders o "
                    "WHERE o.org_id = :org_id AND o.ordered_at >= '{s}' AND o.ordered_at < '{e}' "
                    "AND o.status = 'PAID' GROUP BY DATE(o.ordered_at) ORDER BY d"),
    "platform_compare": ("SELECT p.name AS name, ROUND(CAST(SUM(o.total_amount) AS DECIMAL(18,2)), 2) AS value, o.currency AS currency "
                         "FROM orders o JOIN platforms p ON p.id = o.platform_id WHERE o.org_id = :org_id "
                         "AND o.ordered_at >= '{s}' AND o.ordered_at < '{e}' GROUP BY p.name, o.currency "
                         "ORDER BY value DESC"),
    "product_rank": ("SELECT pr.name AS name, SUM(oi.quantity) AS units, ROUND(CAST(SUM(oi.quantity*oi.unit_price) AS DECIMAL(18,2)), 2) AS revenue "
                     "FROM order_items oi JOIN orders o ON o.id = oi.order_id JOIN products pr ON pr.id = oi.product_id "
                     "WHERE oi.org_id = :org_id AND o.ordered_at >= '{s}' AND o.ordered_at < '{e}' "
                     "GROUP BY pr.name ORDER BY units DESC LIMIT 10"),
    "low_stock_table": ("SELECT s.sku_code AS sku, pr.name AS product, ip.on_hand AS on_hand, ip.safety_stock AS safety_stock "
                        "FROM inventory_positions ip JOIN product_skus s ON s.id = ip.sku_id "
                        "JOIN products pr ON pr.id = s.product_id WHERE ip.org_id = :org_id "
                        "AND (ip.on_hand - ip.committed) < ip.safety_stock ORDER BY on_hand ASC LIMIT 20"),
    "sales_detail_table": ("SELECT o.order_no AS order_no, p.name AS platform, o.total_amount AS amount, "
                           "o.currency AS currency, o.ordered_at AS ordered_at FROM orders o "
                           "LEFT JOIN platforms p ON p.id = o.platform_id WHERE o.org_id = :org_id "
                           "AND o.ordered_at >= '{s}' AND o.ordered_at < '{e}' ORDER BY o.ordered_at DESC LIMIT 50"),
}


class DashboardService:
    def __init__(self, db: Session, org_id: int):
        self.db = db
        self.org_id = org_id

    # ---- 增删改查 ----
    def list_dashboards(self) -> list[Dashboard]:
        return self.db.query(Dashboard).filter(Dashboard.org_id == self.org_id).order_by(Dashboard.id.desc()).all()

    def get(self, dashboard_id: int) -> Dashboard | None:
        return self.db.query(Dashboard).filter(Dashboard.id == dashboard_id,
                                               Dashboard.org_id == self.org_id).first()

    def create(self, name: str, description: str = "", user_id: int | None = None) -> Dashboard:
        d = Dashboard(org_id=self.org_id, name=name, description=description, status="DRAFT",
                      layout={"cards": []}, created_by=user_id)
        self.db.add(d)
        self.db.commit()
        self.db.refresh(d)
        return d

    def save_cards(self, dashboard_id: int, cards: list[dict], user_id: int | None = None) -> Dashboard:
        d = self.get(dashboard_id)
        if not d:
            raise ValueError("Dashboard not found in current organization")
        self.db.query(DashboardCard).filter(DashboardCard.dashboard_id == d.id).delete()
        for c in cards:
            if c.get("card_type") not in CARD_TYPES:
                raise ValueError(f"Unsupported card_type: {c.get('card_type')}")
            self.db.add(DashboardCard(
                org_id=self.org_id, dashboard_id=d.id, card_type=c["card_type"],
                title=c.get("title") or CARD_TYPES[c["card_type"]],
                config=c.get("config") or {}, position_x=int(c.get("x", 0)), position_y=int(c.get("y", 0)),
                width=int(c.get("w", 6)), height=int(c.get("h", 4)), created_by=user_id))
        d.layout = {"cards": cards}
        d.updated_by = user_id
        self.db.commit()
        self.db.refresh(d)
        return d

    def publish(self, dashboard_id: int, user_id: int | None = None) -> dict:
        d = self.get(dashboard_id)
        if not d:
            raise ValueError("Dashboard not found in current organization")
        cards = self.db.query(DashboardCard).filter(DashboardCard.dashboard_id == d.id).all()
        new_version = (d.version or 1) + 1
        snapshot = {
            "dashboard_id": d.id, "name": d.name, "version": new_version,
            "cards": [{"card_type": c.card_type, "title": c.title, "config": c.config,
                       "x": c.position_x, "y": c.position_y, "w": c.width, "h": c.height} for c in cards],
            "published_at": datetime.now(timezone.utc).isoformat(),
        }
        if not snapshot["cards"]:
            raise ValueError("Cannot publish an empty dashboard")
        d.published_layout = snapshot
        d.status = "PUBLISHED"
        d.version = new_version
        self.db.add(DashboardVersion(org_id=self.org_id, dashboard_id=d.id, version=d.version,
                                     layout_snapshot=snapshot, published_by=user_id))
        self.db.commit()
        return snapshot

    def run_card(self, card_type: str, days: int = 30, config: dict | None = None) -> dict:
        """执行单张卡片的查询。单卡失败相互隔离。"""
        template = CARD_SQL.get(card_type)
        if not template:
            return {"card_type": card_type, "success": False, "error": f"Unsupported card: {card_type}"}
        s, e = _range(days)
        sql = template.format(s=s, e=e)
        dao = BiDAO(self.db, self.org_id)
        res = dao.run_readonly(sql)
        return {
            "card_type": card_type,
            "title": CARD_TYPES.get(card_type, card_type),
            "success": res["success"],
            "error": res.get("error"),
            "columns": res.get("columns", []),
            "rows": res.get("rows", []),
            "row_count": res.get("row_count", 0),
            "range_days": days,
        }

    def run_cards(self, cards: list[dict], days: int = 30) -> dict:
        """卡片查询最多 4 个并发。单张卡片失败不影响整屏。"""
        results = []
        failures = 0
        max_workers = min(4, max(1, len(cards)))
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            futures = {ex.submit(self.run_card, c["card_type"], days, c.get("config")): c for c in cards}
            for fut in as_completed(futures):
                try:
                    r = fut.result()
                except Exception as exc:  # 隔离失败影响
                    c = futures[fut]
                    r = {"card_type": c.get("card_type"), "success": False, "error": str(exc), "rows": []}
                if not r.get("success"):
                    failures += 1
                results.append(r)
        order = {c["card_type"]: i for i, c in enumerate(cards)}
        results.sort(key=lambda r: order.get(r["card_type"], 999))
        return {"results": results, "total": len(cards), "failed": failures, "ok": len(cards) - failures}

    # ---- 自然语言 -> 卡片布局 ----
    # ---- 卡片 AI 描述（业务解读与分析说明）----
    def describe_card(self, card_type: str, days: int = 30, config: dict | None = None) -> dict:
        """
        为一张卡片生成业务解读与分析说明。

        解读基于**该卡片实际查询到的真实数据**（不是编造的模板文案）：
        * 指标卡 → 数值 + 环比方向（能算出才说，算不出就说明算不出）；
        * 榜单卡 → 头部集中度、异常项；
        * 趋势卡 → 区间起止变化与波动。

        LLM 未配置时返回**确定性统计摘要**，并标注来源是统计计算而非 AI 生成。
        """
        result = self.run_card(card_type, days, config)
        if not result.get("success"):
            return {"card_type": card_type, "success": False,
                    "error": result.get("error"),
                    "description": "",
                    "notice": "卡片查询失败，无法生成解读（不会凭空描述一张没有数据的卡片）。"}
        summary = summarize_card(result)
        return {
            "card_type": card_type,
            "success": True,
            "title": result.get("title"),
            "description": summary["text"],
            "facts": summary["facts"],
            "source": "DETERMINISTIC",
            "notice": ("解读由卡片真实查询结果确定性统计得出；未接入 LLM 时不会伪装成 AI 文案。"
                       "如需自然语言解读，请在问数 Agent 里提问。"),
        }

    # ---- 版本回退（未发布时可回退到历史版本）----
    def list_versions(self, dashboard_id: int) -> list[dict]:
        d = self.get(dashboard_id)
        if not d:
            raise ValueError("Dashboard not found in current organization")
        rows = (self.db.query(DashboardVersion)
                .filter(DashboardVersion.dashboard_id == d.id,
                        DashboardVersion.org_id == self.org_id)
                .order_by(DashboardVersion.version.desc()).all())
        return [{"version": v.version, "published_at": v.created_at.isoformat() if v.created_at else None,
                 "published_by": v.published_by, "card_count": len((v.layout_snapshot or {}).get("cards", [])),
                 "is_current": v.version == d.version} for v in rows]

    def revert_to_version(self, dashboard_id: int, version: int, user_id: int | None = None) -> dict:
        """
        回退到某个历史发布版本。

        * 只能回退到**本组织**该驾驶舱的历史版本；
        * 回退会生成一个新的版本号（历史不被覆盖，可再次前进）；
        * 只改已发布快照，**不动草稿** —— 草稿是未发布的编辑内容。
        """
        d = self.get(dashboard_id)
        if not d:
            raise ValueError("Dashboard not found in current organization")
        row = (self.db.query(DashboardVersion)
               .filter(DashboardVersion.dashboard_id == d.id,
                       DashboardVersion.org_id == self.org_id,
                       DashboardVersion.version == version).first())
        if not row:
            raise ValueError("版本不存在或不属于当前组织")
        snapshot = row.layout_snapshot or {}
        new_version = (d.version or 1) + 1
        reverted = {**snapshot, "version": new_version,
                    "reverted_from": version,
                    "published_at": datetime.now(timezone.utc).isoformat()}
        d.published_layout = reverted
        d.status = "PUBLISHED"
        d.version = new_version
        self.db.add(DashboardVersion(org_id=self.org_id, dashboard_id=d.id, version=new_version,
                                     layout_snapshot=reverted, published_by=user_id))
        self.db.commit()
        return {"dashboard_id": d.id, "version": new_version, "reverted_from": version,
                "card_count": len(reverted.get("cards", [])),
                "notice": "已回退到历史版本；草稿内容未被修改，历史版本仍可再次回退。"}

    def plan_from_description(self, description: str) -> dict:
        """把自然语言描述映射到卡片组合（确定性关键词映射）。"""
        text = (description or "").lower()
        mapping = [
            (["销售额", "营收", "sales"], "sales_amount"),
            (["订单", "order"], "order_count"),
            (["趋势", "走势", "trend"], "sales_trend"),
            (["平台", "platform"], "platform_compare"),
            (["排名", "排行", "rank"], "product_rank"),
            (["库存", "缺货", "stock"], "low_stock_table"),
            (["利润", "毛利", "profit"], "profit_analysis"),
            (["商品销量", "销量"], "product_sales"),
            (["明细", "detail"], "sales_detail_table"),
        ]
        picked: list[str] = []
        for kws, ctype in mapping:
            if any(k in text for k in kws) and ctype not in picked:
                picked.append(ctype)
        if not picked:
            picked = ["sales_amount", "order_count", "sales_trend"]
        cards = []
        for i, ctype in enumerate(picked[:8]):
            cards.append({"card_type": ctype, "title": CARD_TYPES[ctype], "x": (i % 2) * 6,
                          "y": (i // 2) * 4, "w": 6, "h": 4, "config": {}})
        return {"description": description, "cards": cards, "count": len(cards)}
