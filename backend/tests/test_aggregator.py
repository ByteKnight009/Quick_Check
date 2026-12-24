import pytest

from app.adapters import build_adapters
from app.adapters.base import BaseAdapter
from app.core.cache import CacheService
from app.core.config import Settings
from app.core.http_client import QuickCheckHttpClient
from app.schemas.product import LocationContext, Platform, ProductListing
from app.services.aggregator import PriceAggregator


def _settings() -> Settings:
    return Settings(
        redis_url=None,
        adapter_mode="mock",
        enabled_platforms=["blinkit", "zepto", "instamart"],
        cache_ttl_seconds=120,
        geo_bucket_decimals=2,
    )


@pytest.mark.asyncio
async def test_compare_mock_fanout_and_unit_price_ranking():
    settings = _settings()
    http = QuickCheckHttpClient(settings)
    cache = CacheService(settings)
    agg = PriceAggregator(build_adapters(http, mode="mock"), cache, settings)
    loc = LocationContext(lat=12.9716, lon=77.5946, pincode="560001")

    resp = await agg.compare("amul milk", loc)
    assert resp.total_listings == 3
    assert len(resp.groups) == 1
    assert all(s.ok and not s.cached for s in resp.platform_statuses)

    winner_group = resp.groups[0]
    assert winner_group.best_platform == Platform.ZEPTO
    assert winner_group.best_unit_price == 5.4
    assert winner_group.best_price == 54.0

    await cache.close()
    await http.close()


@pytest.mark.asyncio
async def test_compare_shares_geobucket_cache_and_isolates_other_buckets():
    settings = _settings()
    http = QuickCheckHttpClient(settings)
    cache = CacheService(settings)
    agg = PriceAggregator(build_adapters(http, mode="mock"), cache, settings)

    loc_a = LocationContext(lat=12.9716, lon=77.5946)  # -> 12.97,77.59
    loc_b = LocationContext(lat=12.9741, lon=77.5909)  # -> 12.97,77.59 (same bucket)
    loc_c = LocationContext(lat=25.5941, lon=85.1376)  # -> 25.59,85.14 (different bucket)

    first = await agg.compare("maggi", loc_a)
    second = await agg.compare("  MAGGI  ", loc_b)
    third = await agg.compare("maggi", loc_c)

    assert all(not s.cached for s in first.platform_statuses)
    assert all(s.cached for s in second.platform_statuses)
    assert all(not s.cached for s in third.platform_statuses)
    assert second.total_listings == 3
    assert len(second.groups) == 1

    await cache.close()
    await http.close()


@pytest.mark.asyncio
async def test_compare_isolates_failure_and_does_not_cache_errors():
    class FlakyAdapter(BaseAdapter):
        platform = Platform.BLINKIT

        def __init__(self, http_client: QuickCheckHttpClient) -> None:
            super().__init__(http_client)
            self.calls = 0

        async def search(self, query, location, *, limit=20):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("transient upstream failure")
            return [
                ProductListing(
                    platform=self.platform,
                    product_id="ok-1",
                    title="Tata Salt Iodised",
                    brand="Tata",
                    variant_text="1 kg",
                    selling_price=27.0,
                )
            ]

    settings = _settings()
    http = QuickCheckHttpClient(settings)
    cache = CacheService(settings)
    adapters = build_adapters(http, mode="mock")
    flaky = FlakyAdapter(http)
    adapters[Platform.BLINKIT] = flaky
    agg = PriceAggregator(adapters, cache, settings)
    loc = LocationContext(lat=12.9716, lon=77.5946)

    r1 = await agg.compare("salt", loc)
    by_plat_1 = {s.platform: s for s in r1.platform_statuses}
    assert not by_plat_1[Platform.BLINKIT].ok
    assert by_plat_1[Platform.ZEPTO].ok
    assert by_plat_1[Platform.INSTAMART].ok
    assert r1.total_listings == 2

    # Second call serves Zepto & Instamart from cache while retrying Blinkit
    r2 = await agg.compare("salt", loc)
    by_plat_2 = {s.platform: s for s in r2.platform_statuses}
    assert by_plat_2[Platform.BLINKIT].ok and not by_plat_2[Platform.BLINKIT].cached
    assert by_plat_2[Platform.ZEPTO].cached
    assert by_plat_2[Platform.INSTAMART].cached
    assert flaky.calls == 2
    assert r2.groups[0].best_platform == Platform.BLINKIT

    await cache.close()
    await http.close()


@pytest.mark.asyncio
async def test_live_mode_adapter_error_fails_gracefully():
    settings = _settings()
    http = QuickCheckHttpClient(settings)
    cache = CacheService(settings)
    adapters = build_adapters(http, mode="live")

    async def _raise_blocked(*args, **kwargs):
        raise RuntimeError("Upstream anti-bot gate")

    adapters[Platform.INSTAMART]._fetch_live = _raise_blocked  # type: ignore[method-assign]
    agg = PriceAggregator(adapters, cache, settings)
    loc = LocationContext(lat=12.9716, lon=77.5946)

    resp = await agg.compare("amul milk", loc, platforms=[Platform.INSTAMART])
    assert resp.total_listings == 0
    assert len(resp.platform_statuses) == 1
    assert resp.platform_statuses[0].ok is False
    assert "anti-bot" in (resp.platform_statuses[0].error or "")
    await http.close()

