from fastapi.testclient import TestClient

from app.main import app


def test_ingest_compare_parses_valid_and_isolates_invalid_payloads() -> None:
    instamart_raw = {
        "statusCode": 0,
        "data": {
            "cards": [
                {
                    "card": {
                        "card": {
                            "gridElements": {
                                "infoWithStyle": {
                                    "items": [
                                        {
                                            "displayName": "Kurkure Masala Munch",
                                            "brand": "Kurkure",
                                            "inStock": True,
                                            "variations": [
                                                {
                                                    "skuId": "IM_SKU_1",
                                                    "spinId": "IM_SPIN_1",
                                                    "quantityDescription": "80 g",
                                                    "displayName": "Kurkure Masala Munch",
                                                    "brandName": "Kurkure",
                                                    "listingVariant": True,
                                                    "price": {
                                                        "mrp": {"units": "20", "nanos": 0},
                                                        "offerPrice": {"units": "16", "nanos": 0},
                                                    },
                                                    "inventory": {"inStock": True},
                                                }
                                            ],
                                        }
                                    ]
                                }
                            }
                        }
                    }
                }
            ]
        },
    }

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/ingest/compare",
            json={
                "query": "kurkure",
                "lat": 12.9716,
                "lon": 77.5946,
                "pincode": "560001",
                "payloads": [
                    {"platform": "instamart", "payload": instamart_raw, "latency_ms": 145},
                    {"platform": "blinkit", "payload": {"is_success": False}, "latency_ms": 80},
                ],
            },
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["query"] == "kurkure"
    assert data["total_listings"] == 1
    assert len(data["groups"]) == 1
    assert data["groups"][0]["best_platform"] == "instamart"
    assert data["groups"][0]["best_price"] == 16.0

    statuses = {s["platform"]: s for s in data["platform_statuses"]}
    assert statuses["instamart"]["ok"] is True
    assert statuses["instamart"]["latency_ms"] == 145
    assert statuses["blinkit"]["ok"] is False
    assert statuses["blinkit"]["error"]


def test_ingest_compare_rejects_empty_payload_list() -> None:
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/ingest/compare",
            json={"query": "milk", "payloads": []},
        )
    assert resp.status_code == 422


def test_cache_ingested_results_warms_aggregator_key() -> None:
    import asyncio

    from app.adapters._fixtures import search_mock_catalog
    from app.core.cache import CacheService, build_search_key
    from app.core.config import get_settings
    from app.schemas.product import (
        CompareResponse,
        LocationContext,
        Platform,
        PlatformResult,
    )
    from app.services.ingest import cache_ingested_results

    settings = get_settings()
    cache = CacheService(settings)
    location = LocationContext(lat=12.9716, lon=77.5946, pincode="560001")
    blinkit_items = search_mock_catalog(Platform.BLINKIT, "milk", limit=2)

    response = CompareResponse(
        query="Amul Milk",
        location=location,
        total_listings=len(blinkit_items),
        groups=[],
        platform_statuses=[
            PlatformResult(
                platform=Platform.BLINKIT,
                ok=True,
                items=blinkit_items,
                latency_ms=420,
                cached=False,
                error=None,
            ),
            PlatformResult(
                platform=Platform.ZEPTO,
                ok=False,
                items=[],
                latency_ms=100,
                cached=False,
                error="HTTP 429",
            ),
            PlatformResult(
                platform=Platform.INSTAMART,
                ok=True,
                items=[],
                latency_ms=150,
                cached=False,
                error=None,
            ),
        ],
        total_latency_ms=420,
    )

    written = asyncio.run(cache_ingested_results(response, cache=cache, settings=settings))
    assert written == 1

    bucket = location.geo_bucket(settings.geo_bucket_decimals)
    blinkit_key = build_search_key("blinkit", "Amul Milk", bucket)
    zepto_key = build_search_key("zepto", "Amul Milk", bucket)
    instamart_key = build_search_key("instamart", "Amul Milk", bucket)

    cached_blinkit = asyncio.run(cache.get_json(blinkit_key))
    assert cached_blinkit is not None
    parsed = PlatformResult.model_validate(cached_blinkit)
    assert parsed.ok is True
    assert len(parsed.items) == len(blinkit_items)

    assert asyncio.run(cache.get_json(zepto_key)) is None
    assert asyncio.run(cache.get_json(instamart_key)) is None
