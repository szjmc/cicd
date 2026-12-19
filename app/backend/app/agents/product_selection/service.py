"""商品选品 Agent 服务。"""
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.agents.product_selection.calculators import calculate_score
from app.agents.product_selection.research_assessment import (
    assess_profile, is_test_fact, is_test_source, parse_include_test_data,
)
from app.models.selection import (
    ProductResearchProfile, ProductResearchSource, ProductReview, ProductSelectionResult,
    ProductTestDecision, ProductWeeklyFact,
)


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed == parsed and abs(parsed) != float("inf") else None


class ProductSelectionService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id

    @staticmethod
    def _clean_optional(value):
        text = str(value or "").strip()
        return text or None

    @classmethod
    def _clean_urls(cls, values) -> list[str]:
        if not isinstance(values, (list, tuple)):
            return []
        seen: set[str] = set()
        cleaned: list[str] = []
        for value in values:
            text = cls._clean_optional(value)
            if text and text not in seen:
                seen.add(text)
                cleaned.append(text)
        return cleaned

    def list_profiles(self):
        return self.db.query(ProductResearchProfile).filter(
            ProductResearchProfile.org_id == self.org_id).order_by(ProductResearchProfile.id.desc()).all()

    def fact_stats(self) -> dict:
        """每个档案的周度事实条数与最近一周，供列表页直接显示覆盖情况。"""
        rows = (self.db.query(ProductWeeklyFact.profile_id,
                             func.count(ProductWeeklyFact.id),
                             func.max(ProductWeeklyFact.week_start))
                .filter(ProductWeeklyFact.org_id == self.org_id)
                .group_by(ProductWeeklyFact.profile_id).all())
        return {pid: (int(n or 0), str(mx)[:10] if mx else None) for pid, n, mx in rows}

    def dashboard_stats(self) -> dict[int, dict]:
        """看板摘要：最新一周事实、来源数与最近人工评审/测款决定。

        通过批量聚合为每个档案组装卡片数据，避免看板逐条请求详情产生 N+1。
        """
        fact_counts = (self.db.query(ProductWeeklyFact.profile_id,
                                     func.count(ProductWeeklyFact.id),
                                     func.max(ProductWeeklyFact.week_start))
                       .filter(ProductWeeklyFact.org_id == self.org_id)
                       .group_by(ProductWeeklyFact.profile_id).all())
        latest_week = (self.db.query(ProductWeeklyFact.profile_id.label("profile_id"),
                                     func.max(ProductWeeklyFact.week_start).label("week_start"))
                       .filter(ProductWeeklyFact.org_id == self.org_id)
                       .group_by(ProductWeeklyFact.profile_id).subquery())
        latest_facts = (self.db.query(ProductWeeklyFact)
                        .join(latest_week,
                              (ProductWeeklyFact.profile_id == latest_week.c.profile_id) &
                              (ProductWeeklyFact.week_start == latest_week.c.week_start))
                        .filter(ProductWeeklyFact.org_id == self.org_id)
                        .order_by(ProductWeeklyFact.id.desc()).all())
        sources = (self.db.query(ProductResearchSource.profile_id,
                                 ProductResearchSource.source_type,
                                 func.count(ProductResearchSource.id))
                   .filter(ProductResearchSource.org_id == self.org_id)
                   .group_by(ProductResearchSource.profile_id,
                             ProductResearchSource.source_type).all())
        test_source_profiles = {
            source.profile_id for source in
            self.db.query(ProductResearchSource).filter(
                ProductResearchSource.org_id == self.org_id).all()
            if is_test_source(source)
        }
        fact_sources = (self.db.query(ProductWeeklyFact.profile_id,
                                      ProductWeeklyFact.data_source,
                                      func.count(ProductWeeklyFact.id))
                        .filter(ProductWeeklyFact.org_id == self.org_id)
                        .group_by(ProductWeeklyFact.profile_id,
                                  ProductWeeklyFact.data_source).all())
        latest_review = (self.db.query(ProductReview.profile_id.label("profile_id"),
                                       func.max(ProductReview.id).label("id"))
                         .filter(ProductReview.org_id == self.org_id)
                         .group_by(ProductReview.profile_id).subquery())
        review_rows = (self.db.query(ProductReview.profile_id, ProductReview.decision)
                       .join(latest_review, ProductReview.id == latest_review.c.id)
                       .filter(ProductReview.org_id == self.org_id).all())
        latest_decision = (self.db.query(ProductTestDecision.profile_id.label("profile_id"),
                                         func.max(ProductTestDecision.id).label("id"))
                           .filter(ProductTestDecision.org_id == self.org_id)
                           .group_by(ProductTestDecision.profile_id).subquery())
        decision_rows = (self.db.query(ProductTestDecision.profile_id,
                                       ProductTestDecision.decision)
                         .join(latest_decision, ProductTestDecision.id == latest_decision.c.id)
                         .filter(ProductTestDecision.org_id == self.org_id).all())

        out: dict[int, dict] = {}
        for pid, count, max_week in fact_counts:
            out[pid] = {"weekly_fact_count": int(count or 0),
                        "last_fact_week": str(max_week)[:10] if max_week else None}
        for f in latest_facts:
            row = out.setdefault(f.profile_id, {})
            if "latest_week_start" not in row:
                row.update({
                    "last_fact_week": str(f.week_start)[:10] if f.week_start else None,
                    "latest_week_start": str(f.week_start)[:10] if f.week_start else None,
                    "latest_week_net_revenue": float(f.net_revenue) if f.net_revenue is not None else None,
                    "latest_week_net_sales_qty": f.net_sales_qty,
                    "latest_week_gross_profit": float(f.gross_profit) if f.gross_profit is not None else None,
                    "latest_week_currency": f.currency,
                    "latest_week_data_source": f.data_source,
                })
        for pid, source_type, count in sources:
            row = out.setdefault(pid, {})
            normalized_type = str(source_type or "UNKNOWN").upper()
            row["source_count"] = row.get("source_count", 0) + int(count or 0)
            row.setdefault("source_types", []).append(normalized_type)
            if normalized_type in {"MOCK", "TEST", "SIMULATED"}:
                row["contains_test_data"] = True
        for pid in test_source_profiles:
            out.setdefault(pid, {})["contains_test_data"] = True
        for pid, source_type, count in fact_sources:
            row = out.setdefault(pid, {})
            normalized_type = str(source_type or "UNKNOWN").upper()
            row.setdefault("weekly_fact_source_types", []).append(normalized_type)
            if normalized_type in {"MOCK", "TEST", "SIMULATED"}:
                row["contains_test_data"] = True
        for pid, decision in review_rows:
            row = out.setdefault(pid, {})
            row.setdefault("latest_review_decision", decision)
        for pid, decision in decision_rows:
            row = out.setdefault(pid, {})
            row.setdefault("latest_test_decision", decision)
        return out

    def get(self, pid: int):
        return self.db.query(ProductResearchProfile).filter(
            ProductResearchProfile.id == pid, ProductResearchProfile.org_id == self.org_id).first()

    def create_profile(self, payload: dict) -> ProductResearchProfile:
        p = ProductResearchProfile(org_id=self.org_id, name=payload["name"],
                                   category=payload.get("category"),
                                   target_platform=payload.get("target_platform"),
                                   target_market=payload.get("target_market"),
                                   sku=self._clean_optional(payload.get("sku")),
                                   main_image_url=self._clean_optional(payload.get("main_image_url")),
                                   image_urls=self._clean_urls(payload.get("image_urls")),
                                   video_urls=self._clean_urls(payload.get("video_urls")),
                                   notes=payload.get("notes"),
                                   data_source=payload.get("data_source", "MOCK"),
                                   created_by=self.user_id)
        self.db.add(p)
        self.db.commit()
        self.db.refresh(p)
        return p

    def update_profile_media(self, profile_id: int, payload: dict) -> ProductResearchProfile:
        profile = self.get(profile_id)
        if not profile:
            raise ValueError("Profile not found in current organization")
        profile.sku = self._clean_optional(payload.get("sku"))
        profile.main_image_url = self._clean_optional(payload.get("main_image_url"))
        profile.image_urls = self._clean_urls(payload.get("image_urls"))
        profile.video_urls = self._clean_urls(payload.get("video_urls"))
        profile.updated_by = self.user_id
        self.db.commit()
        self.db.refresh(profile)
        return profile

    def add_source(self, profile_id: int, payload: dict) -> ProductResearchSource:
        if not self.get(profile_id):
            raise ValueError("Profile not found in current organization")
        src = ProductResearchSource(org_id=self.org_id, profile_id=profile_id,
                                    source_type=payload.get("source_type", "MOCK"),
                                    source_name=payload["source_name"],
                                    reference=payload.get("reference"),
                                    fetched_at=datetime.now(timezone.utc),
                                    confidence=payload.get("confidence"),
                                    payload=payload.get("payload"),
                                    created_by=self.user_id)
        self.db.add(src)
        self.db.commit()
        self.db.refresh(src)
        return src

    def add_weekly_fact(self, profile_id: int, payload: dict) -> ProductWeeklyFact:
        if not self.get(profile_id):
            raise ValueError("Profile not found in current organization")
        if payload.get("net_sales_qty") is None or payload.get("net_revenue") is None:
            raise ValueError("净销量和净收入必须由用户明确提供；未知值不能按 0 记录")
        if not str(payload.get("currency") or "").strip():
            raise ValueError("币种必须明确提供；不能假定默认币种")
        fact = ProductWeeklyFact(org_id=self.org_id, profile_id=profile_id,
                                 week_start=datetime.fromisoformat(payload["week_start"]).replace(tzinfo=timezone.utc)
                                 if isinstance(payload["week_start"], str) else payload["week_start"],
                                 net_sales_qty=int(payload["net_sales_qty"]),
                                 net_revenue=float(payload["net_revenue"]),
                                 gross_profit=payload.get("gross_profit"),
                                 competition_index=payload.get("competition_index"),
                                 trend_score=payload.get("trend_score"),
                                 currency=str(payload["currency"]).strip().upper(),
                                 data_source=payload.get("data_source", "MOCK"),
                                 created_by=self.user_id)
        self.db.add(fact)
        self.db.commit()
        self.db.refresh(fact)
        return fact

    def analyze(self, profile_id: int, weights: dict | None = None,
                include_test_data: bool = False) -> dict:
        include_test_data = parse_include_test_data(include_test_data)
        profile = self.get(profile_id)
        if not profile:
            raise ValueError("Profile not found in current organization")
        all_facts = self.db.query(ProductWeeklyFact).filter(
            ProductWeeklyFact.profile_id == profile_id,
            ProductWeeklyFact.org_id == self.org_id).order_by(ProductWeeklyFact.week_start).all()
        sources = (self.db.query(ProductResearchSource)
                   .filter(ProductResearchSource.profile_id == profile_id,
                           ProductResearchSource.org_id == self.org_id)
                   .order_by(ProductResearchSource.fetched_at.desc(),
                             ProductResearchSource.id.desc()).all())
        opportunity_assessment = assess_profile(
            profile, all_facts, sources, include_test_data=include_test_data)
        facts = [f for f in all_facts if include_test_data or not is_test_fact(f)]
        if not facts:
            excluded_facts = opportunity_assessment["data_quality"]["excluded_test_fact_count"]
            excluded_sources = opportunity_assessment["data_quality"]["excluded_test_source_count"]
            excluded_evidence_rows = opportunity_assessment["data_quality"]["excluded_test_evidence_row_count"]
            warnings = []
            if excluded_facts:
                warnings.append(f"默认排除了 {excluded_facts} 条模拟/测试周度事实。")
            if excluded_sources:
                warnings.append(f"默认排除了 {excluded_sources} 条模拟/测试来源记录。")
            if excluded_evidence_rows:
                warnings.append(f"默认排除了 {excluded_evidence_rows} 条来源内标记为测试的结构化证据行。")
            return {"profile_id": profile_id, "has_data": False,
                    "message": ("没有可用的非测试周度事实；" if excluded_facts else "暂无周度事实数据；") +
                               "五维立项证据与待补项仍可查看。",
                    "opportunity_assessment": opportunity_assessment,
                    "warnings": warnings}

        net_qty = sum(int(f.net_sales_qty or 0) for f in facts)
        net_revenue = sum(float(f.net_revenue or 0) for f in facts)
        currencies = {str(f.currency or "UNKNOWN").upper() for f in facts}
        if len(currencies) > 1:
            return {"profile_id": profile_id, "has_data": False,
                    "message": f"存在多种币种 {sorted(currencies)}，禁止跨币种直接汇总；五维证据仍可查看。",
                    "opportunity_assessment": opportunity_assessment,
                    "warnings": ["请按币种拆分周度事实后再做金额汇总。"]}

        latest = facts[-1]
        cost_dimension = opportunity_assessment["dimensions"]["dynamic_cost"]
        cost_calc = (cost_dimension.get("evidence") or {}).get("calculation") or {}
        cost_complete = (cost_dimension.get("status") == "COMPLETE"
                         and cost_calc.get("margin") is not None)
        gross_profit_values = [float(f.gross_profit) for f in facts if f.gross_profit is not None]
        actual_gross_profit_complete = len(gross_profit_values) == len(facts) and bool(facts)
        actual_gross_profit = sum(gross_profit_values) if actual_gross_profit_complete else None
        actual_gross_margin = (actual_gross_profit / net_revenue
                               if actual_gross_profit is not None and net_revenue else None)
        modeled_margin = cost_calc.get("margin") if cost_complete else None
        score_margin = actual_gross_margin if actual_gross_margin is not None else modeled_margin
        score = calculate_score(net_sales_qty=net_qty, net_revenue=net_revenue,
                                competition_index=latest.competition_index,
                                trend_score=latest.trend_score,
                                gross_margin=score_margin, weights=weights)

        estimated_total_cost = None
        estimated_operating_profit = None
        if cost_complete and net_qty > 0:
            unit_total = _number(cost_calc.get("total_cost"))
            modeled_price = _number(cost_calc.get("selling_price"))
            if unit_total is not None and modeled_price is not None:
                estimated_total_cost = round(unit_total * net_qty, 2)
                estimated_operating_profit = round((modeled_price - unit_total) * net_qty, 2)
        if cost_complete:
            profit_warning = ("经营利润为已录入成本模型按目标售价计算的情景估算；"
                              "不是已实现利润，实际销售价格/成本变动需重新核验。")
        elif actual_gross_profit_complete:
            profit_warning = ("周度事实提供了毛利，但运营利润所需的完整成本项缺失；"
                              "不以默认零物流/默认费用补齐。")
        else:
            profit_warning = "动态成本模型不完整，利润保持未知；缺项不按 0 计算。"
        profit = {
            "cost_known": bool(cost_complete),
            "net_revenue": round(net_revenue, 2),
            "total_cost": estimated_total_cost,
            "gross_profit": (round(actual_gross_profit, 2) if actual_gross_profit is not None else None),
            "operating_profit": estimated_operating_profit,
            "gross_margin": (round(actual_gross_margin, 4) if actual_gross_margin is not None
                             else modeled_margin),
            "currency": latest.currency,
            "warning": profit_warning,
            "basis": ("OBSERVED_WEEKLY_GROSS_PROFIT" if actual_gross_profit_complete else
                      "EXPLICIT_COST_MODEL_SCENARIO" if cost_complete else "UNKNOWN"),
            "dynamic_cost_status": cost_dimension.get("status"),
            "missing_inputs": cost_dimension.get("missing_fields") or [],
        }
        assessment_ready = opportunity_assessment["decision_gate"]["status"] == "READY_FOR_HUMAN_REVIEW"
        recommendation = score["recommendation"] if assessment_ready else "REVIEW"
        result = ProductSelectionResult(
            org_id=self.org_id, profile_id=profile_id,
            total_score=score["total_score"], score_breakdown=score["breakdown"],
            competition_score=(score["breakdown"]["competition"]["score"] or 0),
            profit_score=(score["breakdown"]["profit"]["score"] or 0),
            trend_score=(score["breakdown"]["market_trend"]["score"] or 0),
            estimated_cost=estimated_total_cost, estimated_profit=estimated_operating_profit,
            currency=latest.currency, recommendation=recommendation,
            has_unknown_cost=not cost_complete, created_by=self.user_id)
        self.db.add(result)
        profile.status = "SCREENED"
        self.db.commit()
        self.db.refresh(result)
        warnings = [profit_warning]
        if opportunity_assessment["coverage"]["missing_dimensions"]:
            warnings.append("证据待补：" + "、".join(opportunity_assessment["coverage"]["missing_dimensions"]))
        excluded_facts = opportunity_assessment["data_quality"]["excluded_test_fact_count"]
        excluded_sources = opportunity_assessment["data_quality"]["excluded_test_source_count"]
        excluded_evidence_rows = opportunity_assessment["data_quality"]["excluded_test_evidence_row_count"]
        if excluded_facts:
            warnings.append(f"默认排除了 {excluded_facts} 条模拟/测试周度事实。")
        if excluded_sources:
            warnings.append(f"默认排除了 {excluded_sources} 条模拟/测试来源记录。")
        if excluded_evidence_rows:
            warnings.append(f"默认排除了 {excluded_evidence_rows} 条来源内标记为测试的结构化证据行。")
        if opportunity_assessment["data_quality"]["test_data_included_count"]:
            warnings.append("本次显式包含模拟/测试数据；评分仅供开发验证，不可用于业务决策。")
        return {
            "profile_id": profile_id, "has_data": True, "result_id": result.id,
            "net_sales_qty": net_qty, "net_revenue": round(net_revenue, 2),
            "profit": profit, "score": score, "recommendation": result.recommendation,
            "opportunity_assessment": opportunity_assessment,
            "data_sources": sorted({str(f.data_source or "UNKNOWN") for f in facts}),
            "has_mock_data": bool(excluded_facts or excluded_sources or excluded_evidence_rows
                                   or opportunity_assessment["data_quality"]["test_data_included_count"]),
            "warnings": warnings,
        }

    def _unit_cost(self, fact: ProductWeeklyFact) -> float | None:
        # 成本优先取源数据载荷中的值，缺失即为未知（绝不编造）
        sources = self.db.query(ProductResearchSource).filter(
            ProductResearchSource.profile_id == fact.profile_id,
            ProductResearchSource.org_id == self.org_id).all()
        for s in sources:
            if s.payload and isinstance(s.payload, dict) and s.payload.get("unit_cost") is not None:
                return float(s.payload["unit_cost"])
        return None

    def list_results(self):
        return self.db.query(ProductSelectionResult).filter(
            ProductSelectionResult.org_id == self.org_id).order_by(ProductSelectionResult.id.desc()).all()

    def review(self, profile_id: int, decision: str, comment: str = "") -> dict:
        if decision not in ("APPROVE", "REJECT", "REVISE"):
            raise ValueError("decision must be APPROVE|REJECT|REVISE")
        if not self.get(profile_id):
            raise ValueError("Profile not found in current organization")
        r = ProductReview(org_id=self.org_id, profile_id=profile_id, reviewer_id=self.user_id,
                          decision=decision, comment=comment)
        self.db.add(r)
        profile = self.get(profile_id)
        profile.status = "REVIEWED" if decision != "REJECT" else "RESEARCH"
        self.db.commit()
        return {"review_id": r.id, "profile_id": profile_id, "decision": decision}

    def decide(self, profile_id: int, decision: str, reason: str = "") -> dict:
        if decision not in ("PRODUCE", "SUPPLEMENT", "DELIST"):
            raise ValueError("decision must be PRODUCE|SUPPLEMENT|DELIST")
        profile = self.get(profile_id)
        if not profile:
            raise ValueError("Profile not found in current organization")
        reviews = self.db.query(ProductReview).filter(
            ProductReview.profile_id == profile_id, ProductReview.org_id == self.org_id).count()
        if reviews == 0 and decision == "PRODUCE":
            raise ValueError("REVIEW_REQUIRED: 上架决策（PRODUCE）前必须完成人工评审记录")
        d = ProductTestDecision(org_id=self.org_id, profile_id=profile_id, decision=decision,
                                reason=reason, decided_by=self.user_id)
        self.db.add(d)
        profile.status = "DECIDED"
        self.db.commit()
        return {"decision_id": d.id, "profile_id": profile_id, "decision": decision,
                "downstream": "可选品目已可进入商品内容创作流程（需人工发起）"}
