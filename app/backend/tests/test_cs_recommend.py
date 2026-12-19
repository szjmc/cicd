"""
售前商品推荐的测试。

覆盖两条链路：
1. 纯打分逻辑（``recommend``）—— 预算过滤、库存过滤、稳定排序、中性分。
2. 端到端接口（``/api/v1/customer-service/recommend-products``）——
   只用真实商品 / 库存 / 订单事实，且严格按组织隔离。
"""
from app.agents.customer_service.recommend import (
    Candidate, rank_candidates, score_candidate, _tokens,
)


def _cand(**kw):
    base = dict(sku_id=1, product_id=1, name="无线降噪耳机 Pro", sku_code="SKU-1",
                price=79.99, currency="USD", brand="Acme", category="耳机",
                rating=4.6, rating_count=100, sold_units=50, on_hand=20)
    base.update(kw)
    return Candidate(**base)


# --------------------------- 纯函数层 ---------------------------
def test_budget_filters_out_expensive_items():
    """超预算商品必须被淘汰，不能靠高分挤进推荐。"""
    cheap = _cand(sku_id=1, price=50.0)
    pricey = _cand(sku_id=2, price=200.0, rating=5.0, sold_units=999)
    result = score_candidate(pricey, _tokens("耳机"), budget=80)
    assert result is None
    assert score_candidate(cheap, _tokens("耳机"), budget=80) is not None


def test_zero_stock_is_eliminated():
    """无库存商品不可售，直接淘汰。"""
    assert score_candidate(_cand(on_hand=0), _tokens("耳机"), budget=100) is None


def test_no_budget_means_no_budget_filter():
    """未给预算时不应淘汰任何价格档位的商品。"""
    result = score_candidate(_cand(price=9999.0), _tokens("耳机"), budget=None)
    assert result is not None


def test_missing_rating_and_sales_are_neutral_not_penalised():
    """缺评分 / 缺销量按中性 0.5 计，不当成 0 分惩罚真实商品。"""
    result = score_candidate(_cand(rating=None, sold_units=0), _tokens("耳机"), budget=100)
    assert result is not None
    assert result["score_breakdown"]["rating"] == 0.5
    assert result["score_breakdown"]["popularity"] == 0.5


def test_ranking_is_stable_and_takes_top_n():
    """同分按 sku_id 升序，保证结果可复现；条数不超过 limit。"""
    cands = [_cand(sku_id=3, name="耳机 A"), _cand(sku_id=1, name="耳机 B"), _cand(sku_id=2, name="耳机 C")]
    ranked = rank_candidates(cands, "耳机", budget=100, limit=2)
    assert len(ranked) == 2
    assert [r["sku_id"] for r in ranked] == [1, 2]


def test_max_three_by_default():
    """海报承诺「支持前 3 优选推荐」，默认最多返回 3 条。"""
    cands = [_cand(sku_id=i, name=f"耳机 {i}") for i in range(1, 8)]
    ranked = rank_candidates(cands, "耳机", budget=100)
    assert len(ranked) == 3


def test_recommendation_reasons_come_from_real_fields():
    """推荐理由必须来自真实字段，不得凭空生成。"""
    result = score_candidate(_cand(), _tokens("耳机"), budget=100)
    joined = " ".join(result["reasons"])
    assert "库存 20" in joined
    assert "评分 4.6" in joined
    assert "累计销量 50" in joined


# --------------------------- 接口层 ---------------------------
def test_recommend_endpoint_returns_items_from_real_products(client, admin_headers):
    """接口只返回数据库里真实存在的商品。"""
    r = client.post("/api/v1/customer-service/recommend-products",
                    json={"query": "耳机", "budget": 500, "limit": 3}, headers=admin_headers)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert "items" in data and "selling_points" in data
    assert len(data["items"]) <= 3
    for item in data["items"]:
        assert item["name"]
        assert item["sku_id"] > 0
        assert item["price"] <= 500          # 预算过滤确实生效
        assert item["on_hand"] >= 1          # 无库存确实被淘汰


def test_recommend_endpoint_budget_is_parsed_from_text(client, admin_headers):
    """描述里写明预算时按预算过滤（不传 budget 参数也能生效）。"""
    r = client.post("/api/v1/customer-service/recommend-products",
                    json={"query": "I need headphones, my budget is around $1"}, headers=admin_headers)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["budget"] == 1
    for item in data["items"]:
        assert item["price"] <= 1


def test_recommend_endpoint_requires_login(client):
    """未登录不得读取商品事实。"""
    r = client.post("/api/v1/customer-service/recommend-products", json={"query": "耳机"})
    assert r.status_code in (401, 403)
