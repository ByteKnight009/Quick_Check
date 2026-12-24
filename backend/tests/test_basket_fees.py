import pytest

from app.adapters import build_adapters
from app.core.cache import CacheService
from app.core.config import Settings
from app.core.http_client import QuickCheckHttpClient
from app.schemas.product import LocationContext
from app.services.aggregator import PriceAggregator
from app.services.basket import compare_basket, estimate_platform_fees


def test_estimate_platform_fees_tiers_and_membership() -> None:
    small = estimate_platform_fees("blinkit", 60.0)
    assert small.handling_fee == 4.0
    assert small.delivery_fee == 25.0
    assert small.small_cart_fee == 20.0
    assert small.total_fees == 49.0
    assert small.amount_for_free_delivery == 139.0

    mid = estimate_platform_fees("zepto", 150.0)
    assert mid.handling_fee == 5.0
    assert mid.delivery_fee == 25.0
    assert mid.small_cart_fee == 0.0
    assert mid.total_fees == 30.0
    assert mid.amount_for_free_delivery == 49.0

    free = estimate_platform_fees("instamart", 220.0)
    assert free.delivery_fee == 0.0
    assert free.small_cart_fee == 0.0
    assert free.total_fees == 5.0
    assert free.amount_for_free_delivery == 0.0

    pass_waived = estimate_platform_fees("instamart", 150.0, free_delivery=True)
    assert pass_waived.delivery_fee == 0.0
    assert pass_waived.total_fees == 5.0

    disabled = estimate_platform_fees("blinkit", 60.0, include_fees=False)
    assert disabled.total_fees == 0.0


@pytest.mark.asyncio
async def test_compare_basket_models_fees_and_recommends_strategy() -> None:
    settings = Settings(adapter_mode="mock", redis_url=None)
    http = QuickCheckHttpClient(settings)
    cache = CacheService(settings)
    agg = PriceAggregator(build_adapters(http, mode="mock"), cache, settings)
    loc = LocationContext(lat=12.9716, lon=77.5946)

    with_fees = await compare_basket(
        ["Amul milk", "Maggi", "Tata salt"],
        loc,
        agg,
        settings,
        mode="pack",
        include_fees=True,
    )
    assert with_fees.include_fees is True
    assert with_fees.split_order_fees > 0
    assert with_fees.split_order_grand_total == round(
        with_fees.split_order_total + with_fees.split_order_fees, 2
    )
    assert with_fees.best_single_grand_total is not None
    assert with_fees.recommended_strategy in ("single", "split")
    assert with_fees.net_split_savings == round(
        with_fees.best_single_grand_total - with_fees.split_order_grand_total, 2
    )

    no_fees = await compare_basket(
        ["Amul milk", "Maggi", "Tata salt"],
        loc,
        agg,
        settings,
        mode="pack",
        include_fees=False,
    )
    assert no_fees.split_order_fees == 0.0
    assert no_fees.split_order_grand_total == no_fees.split_order_total
    for stats in no_fees.single_platform_totals.values():
        assert stats.fees.total_fees == 0.0
        assert stats.estimated_total == stats.subtotal

    await http.close()