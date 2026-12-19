"""选品工作台服务层：三区状态机、缺项提问、测算与决策留痕。

状态口径（对应需求 §5.1 / §8.1）：

- **CANDIDATE 候选**：证据齐、利润达门槛、风险仅线索级，等待人工决定是否尝试；
- **PENDING 待确认**：存在明确缺项或拿不准的判断，`selection_questions` 逐条列出"缺什么、补什么"；
- **EXCLUDED 已排除**：有明确排除原因与证据，保留历史，可被恢复复查。

所有状态迁移都要留下可解释的理由；规则调整或价格变动只触发**新的一次复查**，
不推翻历史结论（SE-06 / SE-08）。
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.agents.product_selection.pricing import FIELD_LABELS, CostInput, compute_cost
from app.models.selection_pipeline import (SelectionCostModel, SelectionDecision,
                                           SelectionItem, SelectionOffer,
                                           SelectionQuestion, SelectionRiskCheck,
                                           SelectionRun, SelectionSnapshot)

BUCKETS = ("CANDIDATE", "PENDING", "EXCLUDED")
STAGE_ORDER = ("CRAWLED", "FILTERED", "AI_SCREENED", "SOURCING", "PROFIT", "RISK", "REVIEW", "DECIDED")

QUESTION_CODES = {
    "MISSING_LISTING_DATE": ("上架时间缺失", "补充上架时间或提供可核实的上架依据"),
    "MISSING_PRICE": ("当前售价缺失", "补充抓取到的售价与币种"),
    "MISSING_FULFILLMENT": ("发货模式缺失", "确认 FBA / FBM"),
    "VARIANT_OWNERSHIP": ("公开购买量归属不确定（可能是父体总量）", "确认该购买量是否属于当前 ASIN"),
    "SPEC_MISMATCH": ("1688 货源规格/套装件数与目标商品不一致", "补充同款同规格货源链接与对照图"),
    "COST_UNVERIFIED": ("拿货价为未核实报价", "以详情页实际单件成交价重新核价"),
    "RULE_AMBIGUOUS": ("平台费用档位或类目归属存在歧义", "确认类目与适用费用规则版本"),
    "AD_PLAN_UNKNOWN": ("广告投放计划未定", "明确投放或不投放"),
    "BULKY_UNCLEAR": ("尺寸/重量看不准（大件与否不确定）", "补充包装尺寸重量与物流报价"),
    "RATE_MISSING": ("汇率缺失", "补充汇率来源与取值时间"),
    "IP_UNKNOWN": ("商标/专利检索结果需人工判断", "人工复核检索记录与附图，给出是否继续的结论"),
    "PLATFORM_FEE_UNKNOWN": ("平台抽点规则未确认", "确认类目与抽点比例"),
}


def _now():
    return datetime.now(timezone.utc)


class SelectionService:
    def __init__(self, db: Session, org_id: int, user_id: int | None = None):
        self.db = db
        self.org_id = org_id
        self.user_id = user_id

    # ---------------------------------------------------------------- 任务
    def create_run(self, payload: dict) -> SelectionRun:
        criteria = payload.get("criteria") or {}
        run = SelectionRun(
            org_id=self.org_id,
            name=payload.get("name") or "选品扫描任务",
            market=criteria.get("market", "US"),
            category=criteria.get("category", "ALL"),
            criteria=criteria,
            margin_threshold=payload.get("margin_threshold", 0.30),
            status=payload.get("status", "RUNNING"),
            funnel=payload.get("funnel") or {},
            total_scanned=payload.get("total_scanned", 0),
            data_source=payload.get("data_source", "TEST"),
            contains_test_data=payload.get("contains_test_data", True),
            notes=payload.get("notes"),
            created_by=self.user_id,
        )
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        return run

    def list_runs(self) -> list[SelectionRun]:
        """任务列表：**有商品的任务排在前面**，再按采集时间倒序。

        为什么要这么排：工作台首屏默认取第一条任务。如果只按 id 倒序，一条刚建好、
        还没采到商品的空任务会把首屏顶成「三区全 0」——看起来像系统没数据。
        """
        from sqlalchemy import func

        rows = (self.db.query(SelectionRun)
                .filter(SelectionRun.org_id == self.org_id)
                .order_by(SelectionRun.collected_at.desc(), SelectionRun.id.desc()).all())
        counts = dict(self.db.query(SelectionItem.run_id, func.count(SelectionItem.id))
                      .filter(SelectionItem.org_id == self.org_id,
                              SelectionItem.run_id.isnot(None))
                      .group_by(SelectionItem.run_id).all())
        rows.sort(key=lambda r: 0 if counts.get(r.id) else 1)   # 稳定排序，保留时间序
        return rows

    def get_run(self, run_id: int) -> SelectionRun | None:
        return (self.db.query(SelectionRun)
                .filter(SelectionRun.id == run_id, SelectionRun.org_id == self.org_id).first())

    def bucket_counts_by_run(self) -> dict[int, dict]:
        """一次聚合拿到**所有任务**的三区/阶段计数。

        任务列表页需要对每个任务给一组计数，逐个调 ``bucket_counts`` 就是 N+1。
        这里用一条 GROUP BY 查询搞定。
        """
        from sqlalchemy import case, func

        rows = (self.db.query(
                    SelectionItem.run_id, SelectionItem.bucket, SelectionItem.stage,
                    func.count(SelectionItem.id),
                    func.sum(case((SelectionItem.contains_test_data.is_(True), 1),
                                  else_=0)),
                )
                .filter(SelectionItem.org_id == self.org_id)
                .group_by(SelectionItem.run_id, SelectionItem.bucket,
                          SelectionItem.stage).all())
        out: dict[int, dict] = {}
        for run_id, bucket, stage, n, flagged in rows:
            entry = out.setdefault(run_id, {
                "buckets": {b: 0 for b in BUCKETS},
                "stages": {s: 0 for s in STAGE_ORDER},
                "total": 0, "test_flagged": 0,
            })
            entry["buckets"][bucket] = entry["buckets"].get(bucket, 0) + (n or 0)
            entry["stages"][stage] = entry["stages"].get(stage, 0) + (n or 0)
            entry["test_flagged"] += int(flagged or 0)
            entry["total"] += int(n or 0)
        return out

    def bucket_counts(self, run_id: int | None = None) -> dict:
        """三区/阶段计数：用 SQL 聚合，**不把整表拉回内存再数**。

        之前这里是 ``q.all()`` 后在 Python 里数 —— 数据库在公网隧道上时，
        103 行 × 40 列的传输要好几秒，改成 GROUP BY 后只回几行。
        """
        from sqlalchemy import case, func

        # 一次聚合查询同时拿到：分区分桶计数、阶段计数、测试数据标记数
        q = (self.db.query(
                SelectionItem.bucket, SelectionItem.stage,
                func.count(SelectionItem.id),
                func.sum(case((SelectionItem.contains_test_data.is_(True), 1),
                              else_=0)),
            )
            .filter(SelectionItem.org_id == self.org_id))
        if run_id:
            q = q.filter(SelectionItem.run_id == run_id)
        rows = q.group_by(SelectionItem.bucket, SelectionItem.stage).all()
        counts = {b: 0 for b in BUCKETS}
        stages = {s: 0 for s in STAGE_ORDER}
        test_flagged = 0
        total = 0
        for bucket, stage, n, flagged in rows:
            counts[bucket] = counts.get(bucket, 0) + (n or 0)
            stages[stage] = stages.get(stage, 0) + (n or 0)
            test_flagged += int(flagged or 0)
            total += int(n or 0)
        return {"buckets": counts, "stages": stages, "total": total,
                "test_flagged": test_flagged}

    # ---------------------------------------------------------------- 商品
    def list_items(self, run_id: int | None = None, bucket: str | None = None,
                   stage: str | None = None, keyword: str | None = None,
                   market: str | None = None, category: str | None = None,
                   fulfillment: str | None = None, price_min: float | None = None,
                   price_max: float | None = None, margin_min: float | None = None,
                   margin_max: float | None = None, has_questions: bool | None = None,
                   exclude_code: str | None = None, sort: str | None = None,
                   page: int | None = None, page_size: int | None = None,
                   with_facets: bool = False) -> dict | list[SelectionItem]:
        """商品库查询。

        直列条件（run/bucket/stage/关键词/站点/类目/发货/价格/排除码）下推到 SQL；
        **利润率与「是否有待确认」来自派生字段**（最新测算、问题计数），
        数据量小先在本层过滤，调用方拿到的是过滤后的全集再排序分页。
        返回 dict（含 items/total/facets）当 `with_facets=True` 或传了分页参数，
        否则仍返回 list，保持既有调用方兼容。
        """
        q = self.db.query(SelectionItem).filter(SelectionItem.org_id == self.org_id)
        if run_id:
            q = q.filter(SelectionItem.run_id == run_id)
        if bucket:
            q = q.filter(SelectionItem.bucket == bucket)
        if stage:
            q = q.filter(SelectionItem.stage == stage)
        if market:
            q = q.filter(SelectionItem.market == market)
        if category:
            q = q.filter(SelectionItem.category.like(f"%{category}%"))
        if fulfillment:
            q = q.filter(SelectionItem.fulfillment == fulfillment)
        if price_min is not None:
            q = q.filter(SelectionItem.price >= price_min)
        if price_max is not None:
            q = q.filter(SelectionItem.price <= price_max)
        if exclude_code:
            q = q.filter(SelectionItem.exclude_code == exclude_code)
        if keyword:
            like = f"%{keyword}%"
            q = q.filter((SelectionItem.title.like(like)) | (SelectionItem.asin.like(like)))
        sort = (sort or "").lower()
        # 利润率/待确认这两个筛选依赖派生字段，只能在本层做；
        # 其余排序键都是 selection_items 自己的列，可以直接下推到 SQL。
        needs_derived = (margin_min is not None or margin_max is not None
                         or has_questions is not None
                         or sort in ("margin_desc", "margin_asc"))

        facets = None
        if with_facets:
            # 分面统计口径：按「当前任务/组织」全量，不受本次筛选影响，
            # 否则用户勾一个类目后其他类目就从下拉里消失了。
            # 只取参与统计的 5 列，不要把整行 40 列拉回来。
            base = (self.db.query(SelectionItem.category, SelectionItem.market,
                                  SelectionItem.fulfillment, SelectionItem.stage,
                                  SelectionItem.exclude_code)
                    .filter(SelectionItem.org_id == self.org_id))
            if run_id:
                base = base.filter(SelectionItem.run_id == run_id)
            all_rows = base.all()
            def _tally(values):
                out: dict[str, int] = {}
                for v in values:
                    key = v or "未知"
                    out[key] = out.get(key, 0) + 1
                return dict(sorted(out.items(), key=lambda kv: -kv[1]))
            facets = {
                "category": _tally([r[0] for r in all_rows]),
                "market": _tally([r[1] for r in all_rows]),
                "fulfillment": _tally([r[2] for r in all_rows]),
                "stage": _tally([r[3] for r in all_rows]),
                "exclude_code": _tally([r[4] for r in all_rows if r[4]]),
            }

        if not needs_derived:
            # 常见路径：排序与分页全部下推 SQL，只传输当页的几行。
            # 数据库在公网隧道上时，「全量拉回再切片」是列表接口超时的主因。
            order = [SelectionItem.id.asc()]
            if sort == "price_asc":
                order = [SelectionItem.price.asc().nullslast(), SelectionItem.id.asc()]
            elif sort == "price_desc":
                order = [SelectionItem.price.desc().nullslast(), SelectionItem.id.asc()]
            elif sort == "bought_desc":
                order = [SelectionItem.monthly_bought_low.desc().nullslast(),
                         SelectionItem.id.asc()]
            elif sort == "collected_desc":
                order = [SelectionItem.collected_at.desc().nullslast(), SelectionItem.id.asc()]
            paged = with_facets or page is not None or page_size is not None
            if not paged:
                # 没有要求分页时保持原语义：返回全部行（列表）
                return q.order_by(*order).all()
            total = q.order_by(None).count()
            size = page_size or 24
            pg = max(1, page or 1)
            window = q.order_by(*order).limit(size).offset((pg - 1) * size).all()
            summaries = self._item_derived_batch([r.id for r in window])
            return {"items": window, "total": total, "page": pg, "page_size": size,
                    "pages": max(1, (total + size - 1) // size),
                    "summaries": summaries, "facets": facets}

        rows = q.order_by(SelectionItem.id.asc()).all()
        if margin_min is not None or margin_max is not None or has_questions is not None:
            kept = []
            derived = self._item_derived_batch([r.id for r in rows])
            for r in rows:
                summary = derived[r.id]
                m = summary["margin"]
                if margin_min is not None and (m is None or m < margin_min):
                    continue
                if margin_max is not None and (m is None or m > margin_max):
                    continue
                if has_questions is not None and bool(summary["open_questions"]) != has_questions:
                    continue
                kept.append(r)
            rows = kept

        if with_facets or page is not None or page_size is not None:
            summaries = self._item_derived_batch([r.id for r in rows])

            def _key(r: SelectionItem):
                s = summaries[r.id]
                if sort in ("margin_desc", "margin_asc"):
                    m = s["margin"]
                    return (m is not None, m if m is not None else 0)
                if sort == "price_asc":
                    return (float(r.price) if r.price is not None else 0,)
                if sort == "price_desc":
                    return (-(float(r.price) if r.price is not None else 0),)
                if sort == "bought_desc":
                    return (r.monthly_bought_low or 0,)
                if sort == "collected_desc":
                    return (r.collected_at.timestamp() if r.collected_at else 0,)
                return (r.id,)

            rows.sort(key=_key, reverse=sort.endswith("_desc"))
            total = len(rows)
            size = page_size or 24
            pg = max(1, page or 1)
            window = rows[(pg - 1) * size: pg * size]
            return {"items": window, "total": total, "page": pg, "page_size": size,
                    "pages": max(1, (total + size - 1) // size),
                    "summaries": summaries, "facets": facets}
        return rows

    def _item_derived(self, item_id: int) -> dict:
        """只取筛选/排序需要的两个派生值（避免整份 item_summary 的额外查询）。"""
        return self._item_derived_batch([item_id])[item_id]

    def _item_derived_batch(self, item_ids: list[int]) -> dict[int, dict]:
        """批量取派生值：**一次查询拿完所有条目**，避免 N+1。

        为什么必须批量：商品库列表会对每个条目调一次派生查询，
        100 个条目就是 200+ 次数据库往返。数据库在本地时只是慢一点，
        但数据库在**公网隧道**上时（每次往返几百毫秒），这个接口会直接超时 ——
        前端表现为「选品工作台没有数据」。
        """
        empty = {iid: {"margin": None, "passes": None, "open_questions": 0}
                 for iid in item_ids}
        if not item_ids:
            return empty
        from sqlalchemy import func
        # 最新测算：每个 item_id 只取 id 最大的一条
        costs = (self.db.query(SelectionCostModel)
                 .filter(SelectionCostModel.item_id.in_(item_ids))
                 .order_by(SelectionCostModel.id.asc()).all())
        latest_cost: dict[int, SelectionCostModel] = {}
        for c in costs:
            latest_cost[c.item_id] = c
        # 未决问题：按 item_id 一次 group by 计数
        q_counts = dict(self.db.query(SelectionQuestion.item_id,
                                      func.count(SelectionQuestion.id))
                        .filter(SelectionQuestion.item_id.in_(item_ids),
                                SelectionQuestion.status == "OPEN")
                        .group_by(SelectionQuestion.item_id).all())
        out: dict[int, dict] = {}
        for iid in item_ids:
            cost = latest_cost.get(iid)
            out[iid] = {"margin": cost.margin if cost else None,
                        "passes": cost.passes_threshold if cost else None,
                        "open_questions": q_counts.get(iid, 0)}
        return out

    def get_item(self, item_id: int) -> SelectionItem | None:
        return (self.db.query(SelectionItem)
                .filter(SelectionItem.id == item_id, SelectionItem.org_id == self.org_id).first())

    def item_summary(self, it: SelectionItem) -> dict:
        """列表卡片需要的派生字段：最新测算、风险结论、未决问题数。"""
        return self.item_summary_batch([it.id])[it.id]

    def item_summary_batch(self, items: list[SelectionItem]) -> dict[int, dict]:
        """批量取列表卡片的派生字段：**固定 3 次查询**拿完所有条目。

        逐条调用 ``item_summary`` 会产生 3N 次数据库往返。数据库在公网隧道上时，
        一次列表请求要几十秒甚至超时，页面就表现为「没有数据」。
        """
        from sqlalchemy import func

        by_id = {it.id: it for it in items}
        item_ids = list(by_id)
        if not item_ids:
            return {}
        costs = (self.db.query(SelectionCostModel)
                 .filter(SelectionCostModel.item_id.in_(item_ids))
                 .order_by(SelectionCostModel.id.asc()).all())
        latest_cost: dict[int, SelectionCostModel] = {}
        for c in costs:
            latest_cost[c.item_id] = c
        risks_by_item: dict[int, list] = {}
        for r in (self.db.query(SelectionRiskCheck)
                  .filter(SelectionRiskCheck.item_id.in_(item_ids)).all()):
            risks_by_item.setdefault(r.item_id, []).append(r)
        q_counts = dict(self.db.query(SelectionQuestion.item_id,
                                      func.count(SelectionQuestion.id))
                        .filter(SelectionQuestion.item_id.in_(item_ids),
                                SelectionQuestion.status == "OPEN")
                        .group_by(SelectionQuestion.item_id).all())
        out: dict[int, dict] = {}
        for iid in item_ids:
            cost = latest_cost.get(iid)
            risks = risks_by_item.get(iid, [])
            out[iid] = {
                "latest_cost": None if cost is None else {
                    "id": cost.id, "mode": cost.mode, "margin": cost.margin,
                    "passes_threshold": cost.passes_threshold,
                    "status": "OK" if not cost.missing_inputs else "PENDING",
                    "missing_inputs": cost.missing_inputs or [], "total_cost": cost.total_cost,
                    "computed_at": cost.computed_at.isoformat() if cost.computed_at else None,
                    "contains_test_data": cost.contains_test_data,
                },
                "risk": {
                    "checked": len(risks),
                    "levels": [r.similarity_level for r in risks if r.similarity_level],
                    "conclusions": [r.conclusion for r in risks if r.conclusion],
                },
                "open_questions": q_counts.get(iid, 0),
            }
        return out

    def detail(self, item_id: int) -> dict | None:
        """审核资料五组：原始商品 / 货源与规格 / 成本与利润 / 风险检查 / 处理结论。"""
        it = self.get_item(item_id)
        if not it:
            return None
        costs = (self.db.query(SelectionCostModel).filter(SelectionCostModel.item_id == it.id)
                 .order_by(SelectionCostModel.id.desc()).all())
        offers = (self.db.query(SelectionOffer).filter(SelectionOffer.item_id == it.id)
                  .order_by(SelectionOffer.id.desc()).all())
        risks = (self.db.query(SelectionRiskCheck).filter(SelectionRiskCheck.item_id == it.id)
                 .order_by(SelectionRiskCheck.id.desc()).all())
        questions = (self.db.query(SelectionQuestion).filter(SelectionQuestion.item_id == it.id)
                     .order_by(SelectionQuestion.id.desc()).all())
        decisions = (self.db.query(SelectionDecision).filter(SelectionDecision.item_id == it.id)
                     .order_by(SelectionDecision.id.desc()).all())
        snapshots = (self.db.query(SelectionSnapshot).filter(SelectionSnapshot.item_id == it.id)
                     .order_by(SelectionSnapshot.snapshot_date.desc()).limit(30).all())
        return {
            "item": {k: v for k, v in it.__dict__.items() if not k.startswith("_")},
            "groups": {
                "origin": {
                    "asin": it.asin, "url": it.url, "main_image_url": it.main_image_url,
                    "title": it.title, "category": it.category, "brand": it.brand,
                    "price": it.price, "currency": it.currency, "fulfillment": it.fulfillment,
                    "listing_date": it.listing_date.isoformat() if it.listing_date else None,
                    "monthly_bought_text": it.monthly_bought_text,
                    "monthly_bought_range": [it.monthly_bought_low, it.monthly_bought_high],
                    "rank": it.rank, "collected_at": it.collected_at.isoformat() if it.collected_at else None,
                    "variant": {"parent_asin": it.parent_asin, "role": it.variant_role,
                                "confirmed": it.variant_confirmed},
                },
                "sourcing": {
                    "offers": [self._offer_dict(o) for o in offers],
                    "selected": next((self._offer_dict(o) for o in offers if o.is_selected), None),
                },
                "cost": {
                    "models": [self._cost_dict(c) for c in costs],
                    "latest": self._cost_dict(costs[0]) if costs else None,
                },
                "risk": {
                    "checks": [self._risk_dict(r) for r in risks],
                    "highest_level": self._highest_risk(risks),
                    "disclaimer": "系统交付风险线索与证据；未检索到记录不等于无风险，发现商标也不自动等于侵权。",
                },
                "decision": {
                    "ai_advice": it.ai_advice, "ai_reason": it.ai_reason,
                    "bucket": it.bucket, "stage": it.stage,
                    "exclude_code": it.exclude_code, "exclude_reason": it.exclude_reason,
                    "uncertainty_reason": it.uncertainty_reason,
                    "questions": [self._question_dict(q) for q in questions],
                    "history": [self._decision_dict(d) for d in decisions],
                },
            },
            "snapshots": [self._snapshot_dict(s) for s in snapshots],
            "flags": {
                "contains_test_data": it.contains_test_data,
                "test_fields": it.test_fields or [],
                "inherited_from_inputs": [
                    f for f in (it.test_fields or []) if f in ("unit_cost", "first_leg", "last_leg", "storage_share")
                ],
            },
        }

    # ---------------------------------------------------------------- 核价
    def add_offer(self, item_id: int, payload: dict) -> SelectionOffer:
        it = self.get_item(item_id)
        if not it:
            raise LookupError("商品不存在")
        offer = SelectionOffer(org_id=self.org_id, item_id=item_id, created_by=self.user_id,
                               operator_id=self.user_id, **{k: v for k, v in payload.items()
                                                            if hasattr(SelectionOffer, k)})
        if offer.is_selected:
            for old in self.db.query(SelectionOffer).filter(SelectionOffer.item_id == item_id).all():
                old.is_selected = False
        self.db.add(offer)
        self.db.commit()
        self.db.refresh(offer)
        # 规格不符或不可比 → 明确抛待确认问题，而不是照算
        if not offer.spec_matched or not offer.is_comparable:
            self._raise_question(item_id, "SOURCING", "SPEC_MISMATCH")
        return offer

    def select_offer(self, item_id: int, offer_id: int) -> SelectionOffer:
        offers = self.db.query(SelectionOffer).filter(SelectionOffer.item_id == item_id).all()
        target = next((o for o in offers if o.id == offer_id), None)
        if not target:
            raise LookupError("货源记录不存在")
        for o in offers:
            o.is_selected = o.id == offer_id
        self.db.commit()
        self.db.refresh(target)
        return target

    # ---------------------------------------------------------------- 测算
    def compute_profit(self, item_id: int, payload: dict) -> SelectionCostModel:
        it = self.get_item(item_id)
        if not it:
            raise LookupError("商品不存在")
        mode = (payload.get("mode") or (it.fulfillment or "FBM")).upper()
        price = payload.get("selling_price") or it.price
        if price is None:
            raise ValueError("售价缺失，无法测算")

        selected = (self.db.query(SelectionOffer)
                    .filter(SelectionOffer.item_id == item_id, SelectionOffer.is_selected.is_(True))
                    .order_by(SelectionOffer.id.desc()).first())
        unit_cost = payload.get("unit_cost")
        unit_from_offer = False
        if unit_cost is None and selected is not None:
            unit_cost = selected.unit_price
            unit_from_offer = True

        test_fields = list(it.test_fields or [])
        if unit_from_offer and "unit_cost" not in test_fields and it.contains_test_data:
            pass
        inp = CostInput(
            mode=mode,
            selling_price=float(price),
            price_currency=payload.get("price_currency") or it.currency or "USD",
            cost_currency=payload.get("cost_currency", "CNY"),
            fx_rate=payload.get("fx_rate"),
            unit_cost=unit_cost,
            first_leg=payload.get("first_leg"),
            last_leg=payload.get("last_leg"),
            fulfillment_fee=payload.get("fulfillment_fee"),
            storage_share=payload.get("storage_share"),
            ad_plan=payload.get("ad_plan"),
            ad_reserve=payload.get("ad_reserve"),
            platform_fee_rate=payload.get("platform_fee_rate"),
            threshold=float(payload.get("threshold") or 0.30),
            contains_test_data=bool(it.contains_test_data or payload.get("contains_test_data")),
            test_fields=test_fields,
        )
        result = compute_cost(inp)

        model = SelectionCostModel(
            org_id=self.org_id, item_id=item_id, created_by=self.user_id, operator_id=self.user_id,
            mode=mode, selling_price=result["selling_price"],
            price_currency=result["price_currency"], fx_rate=inp.fx_rate,
            fx_source=payload.get("fx_source"), fx_at=payload.get("fx_at") or _now(),
            unit_cost=unit_cost, first_leg=inp.first_leg, last_leg=inp.last_leg,
            fulfillment_fee=inp.fulfillment_fee, storage_share=inp.storage_share,
            ad_reserve=(0.0 if inp.ad_plan == "NONE" else
                        (inp.ad_reserve if inp.ad_reserve is not None
                         else (inp.selling_price * 0.10 if inp.ad_plan == "RESERVE_10PCT" else None))),
            platform_fee_rate=inp.platform_fee_rate,
            total_cost=result["total_cost"], margin=result["margin"],
            threshold=inp.threshold, passes_threshold=result["passes_threshold"],
            missing_inputs=result["missing_inputs"],
            rules=payload.get("rules") or {"platform_fee": payload.get("fee_rule_version"),
                                            "logistics": payload.get("logistics_rule_version")},
            transit_days_max=result["transit_days_max"],
            contains_test_data=result["contains_test_data"],
            test_fields=result["test_fields"] or None,
            note=payload.get("note"),
        )
        self.db.add(model)
        self.db.commit()
        self.db.refresh(model)

        # 缺项 → 逐条提出待确认；不许用 0 凑达标
        for code in result["missing_inputs"]:
            qcode = {"unit_cost": "COST_UNVERIFIED", "fx_rate": "RATE_MISSING",
                     "ad_plan": "AD_PLAN_UNKNOWN",
                     "platform_fee_rate": "PLATFORM_FEE_UNKNOWN",
                     "storage_share": "RULE_AMBIGUOUS"}.get(code)
            if qcode:
                self._raise_question(item_id, "PROFIT", qcode)

        self._refresh_state(it, model)
        self.db.refresh(model)
        return model

    def _refresh_state(self, it: SelectionItem, model: SelectionCostModel) -> None:
        """根据测算与风险结论归入三区。规则：缺项/风险不明 → 待确认；达标且无线索 → 候选。"""
        risks = self.db.query(SelectionRiskCheck).filter(SelectionRiskCheck.item_id == it.id).all()
        has_risk = any(r.conclusion == "RISK" for r in risks)
        has_unknown = any(r.conclusion in (None, "UNKNOWN") for r in risks) or not risks

        it.stage = "PROFIT"
        if model.missing_inputs:
            it.bucket = "PENDING"
            it.uncertainty_reason = "测算存在缺项：" + "、".join(model.missing_inputs)
            return
        if model.passes_threshold is False:
            it.bucket = "EXCLUDED"
            it.exclude_code = "LOW_MARGIN"
            it.exclude_reason = (f"净利率 {model.margin:.1%} 低于门槛 {model.threshold:.0%}"
                                 f"（{model.mode} 口径，售价 {model.selling_price} {model.price_currency}）")
            it.uncertainty_reason = None
            return
        it.exclude_code = None
        it.exclude_reason = None
        if has_risk or has_unknown:
            it.bucket = "PENDING"
            it.uncertainty_reason = ("风险检查存在线索或结论不明，需人工复核"
                                     if has_risk else "尚未完成商标/专利检查")
            it.stage = "RISK"
        else:
            it.bucket = "CANDIDATE"
            it.stage = "REVIEW"
            it.uncertainty_reason = None
        self.db.commit()

    # ---------------------------------------------------------------- 风险
    def add_risk_check(self, item_id: int, payload: dict) -> SelectionRiskCheck:
        it = self.get_item(item_id)
        if not it:
            raise LookupError("商品不存在")
        check = SelectionRiskCheck(org_id=self.org_id, item_id=item_id, created_by=self.user_id,
                                   operator_id=self.user_id,
                                   searched_at=payload.get("searched_at") or _now(),
                                   **{k: v for k, v in payload.items()
                                      if hasattr(SelectionRiskCheck, k) and k != "searched_at"})
        self.db.add(check)
        self.db.commit()
        self.db.refresh(check)

        if check.check_type == "TRADEMARK" and check.conclusion == "RISK":
            self._raise_question(item_id, "RISK", "BRAND_RISK")
        if check.check_type == "PATENT" and check.conclusion in ("UNKNOWN", None):
            self._raise_question(item_id, "RISK", "IP_UNKNOWN")

        cost = (self.db.query(SelectionCostModel).filter(SelectionCostModel.item_id == item_id)
                .order_by(SelectionCostModel.id.desc()).first())
        if cost is not None:
            self._refresh_state(it, cost)
        else:
            it.stage = "RISK"
            if check.conclusion == "RISK":
                it.bucket = "PENDING"
            self.db.commit()
        return check

    # ---------------------------------------------------------------- 决策
    def decide(self, item_id: int, decision: str, reason: str, operator_name: str | None = None) -> dict:
        it = self.get_item(item_id)
        if not it:
            raise LookupError("商品不存在")
        decision = decision.upper()
        if decision not in ("TRY", "ABANDON", "RESTORE", "HOLD"):
            raise ValueError("decision 必须是 TRY / ABANDON / RESTORE / HOLD")
        if decision in ("TRY", "ABANDON") and not (reason or "").strip():
            raise ValueError("决定尝试或放弃必须填写理由（保留可追溯的判断依据）")

        cost = (self.db.query(SelectionCostModel).filter(SelectionCostModel.item_id == item_id)
                .order_by(SelectionCostModel.id.desc()).first())
        open_q = (self.db.query(SelectionQuestion)
                  .filter(SelectionQuestion.item_id == item_id,
                          SelectionQuestion.status == "OPEN").count())
        # 有未决问题或利润未达标时不允许直接标记尝试
        if decision == "TRY" and open_q > 0:
            raise ValueError(f"仍有 {open_q} 个待确认问题未处理，不能标记为尝试")
        if decision == "TRY" and (cost is None or cost.passes_threshold is not True):
            raise ValueError("利润测算未达标或缺失，不能标记为尝试")

        rec = SelectionDecision(org_id=self.org_id, item_id=item_id, decision=decision,
                                reason=reason, operator_id=self.user_id,
                                operator_name=operator_name, decided_at=_now(),
                                context={"margin": None if cost is None else cost.margin,
                                         "mode": None if cost is None else cost.mode,
                                         "cost_model_id": None if cost is None else cost.id,
                                         "open_questions": open_q})
        self.db.add(rec)
        it.last_decision = decision
        it.last_decision_at = _now()
        if decision == "TRY":
            it.bucket = "CANDIDATE"
            it.stage = "DECIDED"
        elif decision == "ABANDON":
            it.bucket = "EXCLUDED"
            it.stage = "DECIDED"
            it.exclude_code = "MANUAL"
            it.exclude_reason = reason
        elif decision == "RESTORE":
            it.bucket = "PENDING"
            it.stage = "REVIEW"
            self._raise_question(item_id, "REVIEW", "IP_UNKNOWN",
                                 question="恢复复查：请确认当前是否仍具备可行性",
                                 required="补充最新的成本、售价与风险复核结论")
        self.db.commit()
        self.db.refresh(it)
        self.db.refresh(rec)          # commit 后属性会过期，不 refresh 会序列化出残缺对象
        return {"item": {k: v for k, v in it.__dict__.items() if not k.startswith("_")},
                "decision": self._decision_dict(rec)}

    def recheck(self, item_id: int, new_price: float | None = None) -> dict:
        """价格变动触发的新一次复查（SE-06）：旧结论不改写，只新增一轮判断。"""
        it = self.get_item(item_id)
        if not it:
            raise LookupError("商品不存在")
        price = float(new_price or it.price or 0)
        cost = (self.db.query(SelectionCostModel)
                .filter(SelectionCostModel.item_id == item_id,
                        SelectionCostModel.unit_cost.isnot(None),
                        SelectionCostModel.total_cost.isnot(None))
                .order_by(SelectionCostModel.id.desc()).first())
        if cost is None:
            raise ValueError("缺少可复用的历史成本记录，无法做价格上涨的粗算复查")
        # 用上次保存的成本结构 + 新售价粗算（不改动旧记录）
        rough_total = cost.total_cost or 0.0
        margin = round((price - rough_total) / price, 4) if price else None
        reaches = margin is not None and margin >= cost.threshold
        if reaches:
            self._raise_question(item_id, "PROFIT", "COST_UNVERIFIED",
                                 question=f"售价上涨至 {price}，粗算净利率 {margin:.1%} 已达门槛，需核实当前货源价",
                                 required="重新确认 1688 实际单件拿货价与运费，再生成新的测算记录")
            it.bucket = "PENDING"
            it.uncertainty_reason = "售价上涨触发的复查：粗算达标，待核实当前货源价格后重算"
        else:
            it.uncertainty_reason = f"价格复查：按新售价粗算净利率 {margin:.1%} 仍未达门槛，保留原结论"
        self.db.commit()
        return {"item_id": item_id, "new_price": price, "rough_margin": margin,
                "reaches_threshold": reaches, "previous_model_id": cost.id,
                "note": it.uncertainty_reason}

    # ---------------------------------------------------------------- 问题
    def list_questions(self, status: str = "OPEN", run_id: int | None = None) -> list[dict]:
        """列出待确认问题（带商品摘要）。

        这里**只取 UI 需要的列**：问题的全部字段 + 商品的 4 个摘要字段
        （id/asin/title/bucket）。之前用的是 ORM 实体 join，会把商品的
        40 列全部实例化成 Python 对象 —— 168 行就要 20 秒 ORM 转换，
        在公网隧道上整个接口要 40 秒。改成 Core 列查询后只要几秒。
        """
        q = (self.db.query(
                SelectionQuestion.id, SelectionQuestion.org_id, SelectionQuestion.item_id,
                SelectionQuestion.stage, SelectionQuestion.code, SelectionQuestion.question,
                SelectionQuestion.required_info, SelectionQuestion.status, SelectionQuestion.answer,
                SelectionQuestion.created_by, SelectionQuestion.created_at, SelectionQuestion.updated_at,
                SelectionQuestion.resolved_by, SelectionQuestion.resolved_at,
                SelectionItem.id.label("item_id"), SelectionItem.asin.label("item_asin"),
                SelectionItem.title.label("item_title"), SelectionItem.bucket.label("item_bucket"),
            )
            .join(SelectionItem, SelectionItem.id == SelectionQuestion.item_id)
            .filter(SelectionQuestion.org_id == self.org_id))
        if status:
            q = q.filter(SelectionQuestion.status == status)
        if run_id:
            q = q.filter(SelectionItem.run_id == run_id)
        out: list[dict] = []
        for row in q.order_by(SelectionQuestion.id.desc()).all():
            d = row._mapping
            item_id = d["item_id"]
            out.append({
                "id": d["id"], "org_id": d["org_id"], "item_id": d["item_id"],
                "stage": d["stage"], "code": d["code"], "question": d["question"],
                "required_info": d["required_info"], "status": d["status"],
                "answer": d["answer"], "created_by": d["created_by"],
                "created_at": d["created_at"].isoformat() if d["created_at"] else None,
                "updated_at": d["updated_at"].isoformat() if d["updated_at"] else None,
                "resolved_by": d["resolved_by"],
                "resolved_at": d["resolved_at"].isoformat() if d["resolved_at"] else None,
                "item": {"id": item_id, "asin": d["item_asin"],
                         "title": d["item_title"], "bucket": d["item_bucket"]},
            })
        return out

    def count_questions(self, status: str = "OPEN", run_id: int | None = None) -> int:
        """只数未决问题条数（overview 用）。

        不要用 ``len(svc.list_questions(...))`` —— 那会把每条问题和关联商品全字段
        拉回内存。在公网隧道上这就是几秒的差距。
        """
        from sqlalchemy import func

        q = (self.db.query(func.count(SelectionQuestion.id))
             .join(SelectionItem, SelectionItem.id == SelectionQuestion.item_id)
             .filter(SelectionQuestion.org_id == self.org_id))
        if status:
            q = q.filter(SelectionQuestion.status == status)
        if run_id:
            q = q.filter(SelectionItem.run_id == run_id)
        return int(q.scalar() or 0)

    def resolve_question(self, qid: int, answer: str, waived: bool = False) -> SelectionQuestion:
        q = (self.db.query(SelectionQuestion)
             .filter(SelectionQuestion.id == qid, SelectionQuestion.org_id == self.org_id).first())
        if not q:
            raise LookupError("问题不存在")
        if not (answer or "").strip():
            raise ValueError("必须填写补充说明才能关闭待确认问题")
        q.status = "WAIVED" if waived else "RESOLVED"
        q.answer = answer
        q.resolved_by = self.user_id
        q.resolved_at = _now()
        self.db.commit()
        self.db.refresh(q)
        return q

    # ---------------------------------------------------------------- 内部
    def _raise_question(self, item_id: int, stage: str, code: str,
                        question: str | None = None, required: str | None = None) -> SelectionQuestion | None:
        exists = (self.db.query(SelectionQuestion)
                  .filter(SelectionQuestion.item_id == item_id, SelectionQuestion.code == code,
                          SelectionQuestion.status == "OPEN").first())
        if exists:
            return None
        title, need = QUESTION_CODES.get(code, (code, ""))
        q = SelectionQuestion(org_id=self.org_id, item_id=item_id, stage=stage, code=code,
                              question=question or title, required_info=required or need,
                              status="OPEN", created_by=self.user_id)
        self.db.add(q)
        self.db.commit()
        return q

    @staticmethod
    def _highest_risk(risks) -> str:
        order = {"HIGH": 4, "MEDIUM": 3, "LOW": 2, "UNKNOWN": 1, "NONE": 0}
        best = "NONE"
        for r in risks:
            lvl = r.similarity_level or "UNKNOWN"
            if order.get(lvl, 0) > order.get(best, 0):
                best = lvl
        return best if risks else "NOT_CHECKED"

    @staticmethod
    def _offer_dict(o: SelectionOffer) -> dict:
        return {k: (v.isoformat() if hasattr(v, "isoformat") else v)
                for k, v in o.__dict__.items() if not k.startswith("_")}

    @staticmethod
    def _cost_dict(c: SelectionCostModel) -> dict:
        d = {k: (v.isoformat() if hasattr(v, "isoformat") else v)
             for k, v in c.__dict__.items() if not k.startswith("_")}
        # 明细行不入库（同一行输入可推导），详情页按存储的原币金额重算一遍 outline
        d["parts"] = SelectionService.cost_parts(c)
        d["missing_labels"] = [FIELD_LABELS.get(m, m) for m in (c.missing_inputs or [])]
        return d

    @staticmethod
    def cost_parts(c: SelectionCostModel) -> list:
        """按已存的测算输入重算成本明细（纯函数，不落库、不改写历史）。"""
        def num(v):
            return float(v) if v is not None else None

        try:
            ad = num(c.ad_reserve)
            inp = CostInput(
                mode=(c.mode or "FBM").upper(),
                selling_price=float(c.selling_price),
                price_currency=c.price_currency or "USD",
                cost_currency="CNY",
                fx_rate=num(c.fx_rate),
                unit_cost=num(c.unit_cost),
                first_leg=num(c.first_leg),
                last_leg=num(c.last_leg),
                fulfillment_fee=num(c.fulfillment_fee),
                storage_share=num(c.storage_share),
                ad_plan=("NONE" if not ad else "RESERVE_10PCT"),
                ad_reserve=ad or None,
                platform_fee_rate=c.platform_fee_rate,
                threshold=c.threshold or 0.30,
                contains_test_data=bool(c.contains_test_data),
                test_fields=list(c.test_fields or []),
            )
            return compute_cost(inp)["parts"]
        except Exception:
            return []

    @staticmethod
    def _risk_dict(r: SelectionRiskCheck) -> dict:
        return {k: (v.isoformat() if hasattr(v, "isoformat") else v)
                for k, v in r.__dict__.items() if not k.startswith("_")}

    @staticmethod
    def _question_dict(q: SelectionQuestion) -> dict:
        return {k: (v.isoformat() if hasattr(v, "isoformat") else v)
                for k, v in q.__dict__.items() if not k.startswith("_")}

    @staticmethod
    def _decision_dict(d: SelectionDecision) -> dict:
        return {k: (v.isoformat() if hasattr(v, "isoformat") else v)
                for k, v in d.__dict__.items() if not k.startswith("_")}

    @staticmethod
    def _snapshot_dict(s: SelectionSnapshot) -> dict:
        return {k: (v.isoformat() if hasattr(v, "isoformat") else v)
                for k, v in s.__dict__.items() if not k.startswith("_")}
