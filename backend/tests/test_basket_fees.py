import pytest

from app.adapters import build_adapters
from app.core.cache import CacheService
from app.core.config import Settings
from app.core.http_client import QuickCheckHttpClient
from app.schemas.product import (
    CompareResponse,
    LocationContext,
    MatchedProductGroup,
    Platform,
    ProductListing,
    QuantityUnit,
)
from app.services.aggregator import PriceAggregator
from app.services.basket import compare_basket, estimate_platform_fees


def _listing(
    platform: Platform,
    pid: str,
    title: str,
    variant: str,
    base_qty: float,
    unit: QuantityUnit,
    price: float,
) -> ProductListing:
    ppu = round((price / base_qty) * 100.0, 2)
    label = "₹/100ml" if unit == QuantityUnit.ML else "₹/100g"
    return ProductListing(
        platform=platform,
        product_id=pid,
        title=title,
        variant_text=variant,
        quantity_value=base_qty,
        quantity_unit=unit,
        selling_price=price,
        price_per_base_unit=ppu,
        price_unit_label=label,
        in_stock=True,
    )


def _compare_resp(query: str, loc: LocationContext, listings: list[ProductListing]) -> CompareResponse:
    unit = listings[0].quantity_unit
    return CompareResponse(
        query=query,
        location=loc,
        adapter_mode="live",
        groups=[
            MatchedProductGroup(
                group_id=f"g-{query}",
                canonical_title=listings[0].title,
                quantity_unit=unit,
                listings=listings,
            )
        ],
    )


def test_estimate_platform_fees_tiers_and_membership() -> None:
    small = estimate_platform_fees("blinkit", 60.0)
    assert small.handling_fee == 13.0
    assert small.delivery_fee == 35.0
    assert small.small_cart_fee == 20.0
    assert small.total_fees == 68.0
    assert small.amount_for_free_delivery == 139.0

    mid = estimate_platform_fees("zepto", 150.0)
    assert mid.handling_fee == 13.0
    assert mid.delivery_fee == 30.0
    assert mid.small_cart_fee == 0.0
    assert mid.total_fees == 43.0
    assert mid.amount_for_free_delivery == 49.0

    free = estimate_platform_fees("instamart", 220.0)
    assert free.delivery_fee == 0.0
    assert free.small_cart_fee == 0.0
    assert free.total_fees == 13.68
    assert free.amount_for_free_delivery == 0.0

    pass_waived = estimate_platform_fees("instamart", 150.0, free_delivery=True)
    assert pass_waived.delivery_fee == 0.0
    assert pass_waived.total_fees == 13.68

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


@pytest.mark.asyncio
async def test_tied_items_consolidate_onto_single_app_no_fake_split() -> None:
    settings = Settings(
        adapter_mode="mock",
        redis_url=None,
        enabled_platforms=["blinkit", "zepto", "instamart"],
    )
    http = QuickCheckHttpClient(settings)
    cache = CacheService(settings)
    agg = PriceAggregator(build_adapters(http, mode="mock"), cache, settings)
    loc = LocationContext(lat=12.9716, lon=77.5946)

    # Reproduces Screenshot 2: Blinkit strictly beats Zepto on milk; Maggi/Salt/Coke are tied
    prefetched = {
        "amul milk": _compare_resp(
            "Amul milk",
            loc,
            [
                _listing(Platform.BLINKIT, "b1", "Amul Taaza Toned Milk", "500 ml", 500, QuantityUnit.ML, 31),
                _listing(Platform.ZEPTO, "z1", "Amul Taaza Toned Milk", "1 ltr", 1000, QuantityUnit.ML, 80),
            ],
        ),
        "maggi": _compare_resp(
            "Maggi",
            loc,
            [
                _listing(Platform.ZEPTO, "z2", "Maggi Masala", "560 g", 560, QuantityUnit.G, 101),
                _listing(Platform.BLINKIT, "b2", "Maggi Masala", "560 g", 560, QuantityUnit.G, 101),
            ],
        ),
        "tata salt": _compare_resp(
            "Tata salt",
            loc,
            [
                _listing(Platform.ZEPTO, "z3", "Tata Salt Superlite", "1 kg", 1000, QuantityUnit.G, 77),
                _listing(Platform.BLINKIT, "b3", "Tata Salt Superlite", "1 kg", 1000, QuantityUnit.G, 77),
            ],
        ),
        "coca cola": _compare_resp(
            "Coca Cola",
            loc,
            [
                _listing(Platform.ZEPTO, "z4", "Coca-Cola Soft Drink", "2 ltr", 2000, QuantityUnit.ML, 90),
                _listing(Platform.BLINKIT, "b4", "Coca-Cola Soft Drink", "2 ltr", 2000, QuantityUnit.ML, 90),
            ],
        ),
    }

    res = await compare_basket(
        ["Amul milk", "Maggi", "Tata salt", "Coca Cola"],
        loc,
        agg,
        settings,
        mode="unit",
        include_fees=True,
        prefetched_comparisons=prefetched,
    )
    assert res.recommended_strategy == "single"
    assert res.best_single_platform == "blinkit"
    assert list(res.split_platform_carts.keys()) == ["blinkit"]
    assert res.split_platform_carts["blinkit"].item_count == 4
    assert res.split_platform_carts["blinkit"].subtotal == 299.0
    assert res.split_platform_carts["blinkit"].fees.delivery_fee == 0.0
    assert all(item.best_option and item.best_option.platform == "blinkit" for item in res.items)
    await http.close()


@pytest.mark.asyncio
async def test_pack_mode_never_creates_wasteful_three_app_split() -> None:
    settings = Settings(
        adapter_mode="mock",
        redis_url=None,
        enabled_platforms=["blinkit", "zepto", "instamart"],
    )
    http = QuickCheckHttpClient(settings)
    cache = CacheService(settings)
    agg = PriceAggregator(build_adapters(http, mode="mock"), cache, settings)
    loc = LocationContext(lat=12.9716, lon=77.5946)

    # Reproduces Screenshot 1: ties on milk/maggi/salt, Instamart cheaper only on Coke
    prefetched = {
        "amul milk": _compare_resp(
            "Amul milk",
            loc,
            [
                _listing(Platform.ZEPTO, "z1", "Amul Cow Milk", "500 ml", 500, QuantityUnit.ML, 33),
                _listing(Platform.BLINKIT, "b1", "Amul Cow Milk", "500 ml", 500, QuantityUnit.ML, 33),
                _listing(Platform.INSTAMART, "i1", "Amul Cow Milk", "1 ltr", 1000, QuantityUnit.ML, 65),
            ],
        ),
        "maggi": _compare_resp(
            "Maggi",
            loc,
            [
                _listing(Platform.BLINKIT, "b2", "Maggi", "95 g", 95, QuantityUnit.G, 25),
                _listing(Platform.ZEPTO, "z2", "Maggi", "95 g", 95, QuantityUnit.G, 25),
                _listing(Platform.INSTAMART, "i2", "Maggi", "95 g", 95, QuantityUnit.G, 25),
            ],
        ),
        "tata salt": _compare_resp(
            "Tata salt",
            loc,
            [
                _listing(Platform.BLINKIT, "b3", "Tata Salt", "1 kg", 1000, QuantityUnit.G, 77),
                _listing(Platform.ZEPTO, "z3", "Tata Salt", "1 kg", 1000, QuantityUnit.G, 77),
                _listing(Platform.INSTAMART, "i3", "Tata Salt", "1 kg", 1000, QuantityUnit.G, 77),
            ],
        ),
        "coca cola": _compare_resp(
            "Coca Cola",
            loc,
            [
                _listing(Platform.BLINKIT, "b4", "Coca-Cola", "180 ml", 180, QuantityUnit.ML, 35),
                _listing(Platform.ZEPTO, "z4", "Coca-Cola", "750 ml", 750, QuantityUnit.ML, 38),
                _listing(Platform.INSTAMART, "i4", "Coca-Cola", "250 ml", 250, QuantityUnit.ML, 20),
            ],
        ),
    }

    with_fees = await compare_basket(
        ["Amul milk", "Maggi", "Tata salt", "Coca Cola"],
        loc,
        agg,
        settings,
        mode="pack",
        include_fees=True,
        prefetched_comparisons=prefetched,
    )
    assert with_fees.recommended_strategy == "single"
    assert len(with_fees.split_platform_carts) == 1

    no_fees = await compare_basket(
        ["Amul milk", "Maggi", "Tata salt", "Coca Cola"],
        loc,
        agg,
        settings,
        mode="pack",
        include_fees=False,
        prefetched_comparisons=prefetched,
    )
    assert no_fees.split_order_total == 155.0
    # Consolidates ties into 2 apps (never 3)
    assert len(no_fees.split_platform_carts) == 2
    await http.close()


@pytest.mark.asyncio
async def test_unit_mode_does_not_split_for_smaller_pack_fake_savings() -> None:
    settings = Settings(
        adapter_mode="mock",
        redis_url=None,
        enabled_platforms=["blinkit", "zepto", "instamart", "bigbasket"],
    )
    http = QuickCheckHttpClient(settings)
    cache = CacheService(settings)
    agg = PriceAggregator(build_adapters(http, mode="mock"), cache, settings)
    loc = LocationContext(lat=12.9716, lon=77.5946)

    # Blinkit has 280g Maggi (Rs 60) vs Zepto/BB 840g (Rs 162/156); must not fake-split to Blinkit
    prefetched = {
        "amul milk": _compare_resp(
            "Amul milk",
            loc,
            [
                _listing(Platform.BLINKIT, "b1", "Amul Taaza Toned Milk", "500 ml", 500, QuantityUnit.ML, 30),
                _listing(Platform.ZEPTO, "z1", "Amul Taaza Toned Milk", "500 ml", 500, QuantityUnit.ML, 30),
                _listing(Platform.INSTAMART, "i1", "Amul Taaza Toned Milk", "500 ml", 500, QuantityUnit.ML, 42),
                _listing(Platform.BIGBASKET, "bb1", "Amul Taaza Toned Milk", "500 ml", 500, QuantityUnit.ML, 42),
            ],
        ),
        "maggi": _compare_resp(
            "Maggi",
            loc,
            [
                _listing(Platform.BLINKIT, "b2", "Maggi Masala", "280 g", 280, QuantityUnit.G, 60),
                _listing(Platform.ZEPTO, "z2", "Maggi Masala", "840 g", 840, QuantityUnit.G, 162),
                _listing(Platform.BIGBASKET, "bb2", "Maggi Masala", "2x420 g", 840, QuantityUnit.G, 156),
            ],
        ),
        "tata salt": _compare_resp(
            "Tata salt",
            loc,
            [
                _listing(Platform.ZEPTO, "z3", "Tata Crystal Salt", "1 kg", 1000, QuantityUnit.G, 22),
                _listing(Platform.INSTAMART, "i3", "Tata Crystal Salt", "1 kg", 1000, QuantityUnit.G, 21),
            ],
        ),
        "coca cola": _compare_resp(
            "Coca Cola",
            loc,
            [
                _listing(Platform.BLINKIT, "b4", "Coca-Cola", "2.25 ltr", 2250, QuantityUnit.ML, 87),
                _listing(Platform.ZEPTO, "z4", "Coca-Cola", "2.2 ltr", 2200, QuantityUnit.ML, 85),
                _listing(Platform.INSTAMART, "i4", "Coca-Cola", "1.25 ltr x 2", 2500, QuantityUnit.ML, 132),
                _listing(Platform.BIGBASKET, "bb4", "Coca-Cola", "2.25 L", 2250, QuantityUnit.ML, 74.5),
            ],
        ),
    }

    res = await compare_basket(
        ["Amul milk", "Maggi", "Tata salt", "Coca Cola"],
        loc,
        agg,
        settings,
        mode="unit",
        include_fees=True,
        prefetched_comparisons=prefetched,
    )
    assert res.recommended_strategy == "single"
    assert res.best_single_platform == "zepto"
    assert list(res.split_platform_carts.keys()) == ["zepto"]
    assert res.split_order_grand_total == 312.0
    await http.close()
