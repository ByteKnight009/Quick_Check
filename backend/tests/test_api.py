import pytest
from fastapi.testclient import TestClient

from app.adapters import build_adapters
from app.core.cache import CacheService
from app.core.config import Settings
from app.core.http_client import QuickCheckHttpClient
from app.main import create_app
from app.mcp.server import (
    _compare_prices_impl,
    _get_cheapest_basket_impl,
    _list_supported_platforms_impl,
    configure_runtime,
    mcp,
    reset_runtime,
)
from app.services.aggregator import PriceAggregator


def _test_settings() -> Settings:
    return Settings(
        redis_url=None,
        adapter_mode="mock",
        enabled_platforms=["blinkit", "zepto", "instamart"],
        cache_ttl_seconds=120,
        geo_bucket_decimals=2,
    )


def test_root_health_and_platforms():
    with TestClient(create_app(_test_settings()), base_url="http://127.0.0.1:8000") as client:
        root = client.get("/")
        assert root.status_code == 200
        body = root.json()
        assert body["adapter_mode"] == "mock"
        assert body["mcp"] == "/mcp/"

        health = client.get("/api/v1/health")
        assert health.status_code == 200
        h = health.json()
        assert h["status"] == "ok"
        assert h["cache_backend"] == "memory"

        plats = client.get("/api/v1/platforms")
        assert plats.status_code == 200
        assert plats.json()["enabled_platforms"] == ["blinkit", "zepto", "instamart"]


def test_compare_endpoint_and_cache_hit():
    with TestClient(create_app(_test_settings()), base_url="http://127.0.0.1:8000") as client:
        r1 = client.get("/api/v1/compare", params={"q": "amul milk"})
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["total_listings"] == 3
        assert d1["groups"][0]["best_platform"] == "zepto"
        assert d1["groups"][0]["best_unit_price"] == 5.4
        assert all(not s["cached"] for s in d1["platform_statuses"])

        r2 = client.get("/api/v1/compare", params={"q": "amul milk"})
        assert r2.status_code == 200
        assert all(s["cached"] for s in r2.json()["platform_statuses"])


def test_compare_platform_filter_and_validation():
    with TestClient(create_app(_test_settings()), base_url="http://127.0.0.1:8000") as client:
        filtered = client.get(
            "/api/v1/compare",
            params={
                "q": "amul milk",
                "lat": 12.9716,
                "lon": 77.5946,
                "platforms": ["blinkit", "instamart"],
            },
        )
        assert filtered.status_code == 200
        data = filtered.json()
        assert [s["platform"] for s in data["platform_statuses"]] == ["blinkit", "instamart"]
        assert data["location"]["pincode"] is None

        assert client.get("/api/v1/compare", params={"q": "milk", "lat": 12.97}).status_code == 422
        assert client.get("/api/v1/compare", params={"q": "   "}).status_code == 422
        assert client.get("/api/v1/compare", params={"q": "milk", "pincode": "123"}).status_code == 422


def test_mounted_mcp_http_initialize_handshake():
    with TestClient(create_app(_test_settings()), base_url="http://127.0.0.1:8000") as client:
        resp = client.post(
            "/mcp/",
            headers={
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "pytest-client", "version": "0.1.0"},
                },
            },
        )
        assert resp.status_code == 200
        assert "QuickCheck Price Aggregator" in resp.text


@pytest.mark.asyncio
async def test_mcp_tool_registry_and_implementations():
    settings = _test_settings()
    http = QuickCheckHttpClient(settings)
    cache = CacheService(settings)
    agg = PriceAggregator(build_adapters(http, mode="mock"), cache, settings)
    configure_runtime(settings, cache, agg, http_client=http)
    try:
        tools = await mcp.list_tools()
        tool_names = {t.name for t in tools}
        assert {"list_supported_platforms", "compare_prices", "get_cheapest_basket"} <= tool_names

        info = _list_supported_platforms_impl()
        assert "blinkit" in info["enabled_platforms"]

        comp = await _compare_prices_impl("amul milk")
        assert comp["total_listings"] == 3
        assert comp["groups"][0]["best_platform"] == "zepto"

        basket = await _get_cheapest_basket_impl(["amul milk", "tata salt", "maggi"])
        assert basket["item_count"] == 3
        assert basket["split_order_total"] > 0
        assert basket["single_platform_totals"]["blinkit"]["complete_basket"] is False
        assert "tata salt" in basket["single_platform_totals"]["blinkit"]["missing_items"]
        assert basket["single_platform_totals"]["zepto"]["complete_basket"] is True
    finally:
        reset_runtime()
        await cache.close()
        await http.close()


def test_basket_endpoint_and_validation():
    with TestClient(create_app(_test_settings()), base_url="http://127.0.0.1:8000") as client:
        resp = client.post(
            "/api/v1/basket",
            json={"items": ["amul milk", "tata salt", "maggi", "Amul Milk"]},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["item_count"] == 3
        assert data["split_order_total"] > 0
        assert data["best_single_platform"] is not None
        assert data["single_platform_totals"]["blinkit"]["complete_basket"] is False
        assert data["single_platform_totals"]["zepto"]["complete_basket"] is True
        assert data["items"][0]["platform_options"]

        assert client.post("/api/v1/basket", json={"items": []}).status_code == 422
        assert client.post("/api/v1/basket", json={"items": ["   "]}).status_code == 422
        assert client.post("/api/v1/basket", json={"items": ["milk"], "lat": 12.9}).status_code == 422


def test_basket_unit_mode():
    with TestClient(create_app(_test_settings()), base_url="http://127.0.0.1:8000") as client:
        resp = client.post(
            "/api/v1/basket",
            json={"items": ["amul milk", "maggi"], "mode": "unit"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["mode"] == "unit"
        assert data["split_order_total"] > 0
