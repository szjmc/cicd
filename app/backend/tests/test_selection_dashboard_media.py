"""选品分析看板卡片摘要、数据源总表与商品媒体元数据。"""


def test_selection_dashboard_and_media_crud(client, admin_headers):
    created = client.post(
        "/api/v1/product-selection/profiles",
        headers=admin_headers,
        json={
            "name": "看板候选商品",
            "data_source": "INTERNAL",
            "sku": "DASH-SKU-01",
            "main_image_url": "https://example.test/product.jpg",
            "image_urls": ["https://example.test/product.jpg"],
            "video_urls": ["https://example.test/demo.mp4"],
        },
    )
    assert created.status_code == 200, created.text
    profile_id = created.json()["data"]["id"]

    fact = client.post(
        f"/api/v1/product-selection/profiles/{profile_id}/facts",
        headers=admin_headers,
        json={
            "week_start": "2026-11-16",
            "net_sales_qty": 8,
            "net_revenue": 720.5,
            "currency": "USD",
            "data_source": "INTERNAL",
        },
    )
    assert fact.status_code == 200, fact.text

    source = client.post(
        f"/api/v1/product-selection/profiles/{profile_id}/sources",
        headers=admin_headers,
        json={
            "source_type": "INTERNAL",
            "source_name": "运营周报",
            "reference": "weekly-report-01",
            "confidence": 0.9,
            "payload": {},
        },
    )
    assert source.status_code == 200, source.text

    rows = client.get("/api/v1/product-selection/profiles", headers=admin_headers).json()["data"]
    profile = next(row for row in rows if row["id"] == profile_id)
    assert profile["sku"] == "DASH-SKU-01"
    assert profile["weekly_fact_count"] == 1
    assert profile["latest_week_net_revenue"] == 720.5
    assert profile["latest_week_currency"] == "USD"
    assert profile["source_count"] == 1

    registry = client.get("/api/v1/product-selection/sources", headers=admin_headers).json()["data"]
    entry = next(row for row in registry if row["id"] == source.json()["data"]["id"])
    assert entry["profile_name"] == "看板候选商品"
    assert entry["profile_sku"] == "DASH-SKU-01"

    updated = client.put(
        f"/api/v1/product-selection/profiles/{profile_id}/media",
        headers=admin_headers,
        json={
            "sku": "DASH-SKU-02",
            "main_image_url": "https://example.test/updated.jpg",
            "image_urls": ["https://example.test/updated.jpg", "https://example.test/detail.jpg"],
            "video_urls": [],
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["sku"] == "DASH-SKU-02"
    assert updated.json()["data"]["image_urls"] == [
        "https://example.test/updated.jpg",
        "https://example.test/detail.jpg",
    ]
    assert updated.json()["data"]["video_urls"] == []
