import asyncio
import time
from dataclasses import dataclass

from app.core.config import Settings
from app.schemas.basket import (
    BasketItemResult,
    BasketMode,
    BasketOption,
    BasketResponse,
    CheckoutStrategy,
    PlatformFeeBreakdown,
    SinglePlatformBasket,
    SplitPlatformCart,
)
from app.schemas.product import (
    CompareResponse,
    LocationContext,
    Platform,
    ProductListing,
)
from app.services.aggregator import PriceAggregator


@dataclass(frozen=True, slots=True)
class PlatformFeeRule:
    handling_fee: float
    delivery_fee: float
    free_delivery_threshold: float
    small_cart_fee: float
    small_cart_threshold: float


# Typical Indian quick-commerce fee estimates (INR)
_DEFAULT_FEE_RULES: dict[str, PlatformFeeRule] = {
    Platform.BLINKIT.value: PlatformFeeRule(
        handling_fee=4.0,
        delivery_fee=25.0,
        free_delivery_threshold=199.0,
        small_cart_fee=20.0,
        small_cart_threshold=99.0,
    ),
    Platform.ZEPTO.value: PlatformFeeRule(
        handling_fee=5.0,
        delivery_fee=25.0,
        free_delivery_threshold=199.0,
        small_cart_fee=25.0,
        small_cart_threshold=99.0,
    ),
    Platform.INSTAMART.value: PlatformFeeRule(
        handling_fee=5.0,
        delivery_fee=25.0,
        free_delivery_threshold=199.0,
        small_cart_fee=20.0,
        small_cart_threshold=99.0,
    ),
    Platform.BIGBASKET.value: PlatformFeeRule(
        handling_fee=5.0,
        delivery_fee=25.0,
        free_delivery_threshold=199.0,
        small_cart_fee=15.0,
        small_cart_threshold=99.0,
    ),
    Platform.FLIPKART_MINUTES.value: PlatformFeeRule(
        handling_fee=5.0,
        delivery_fee=25.0,
        free_delivery_threshold=199.0,
        small_cart_fee=15.0,
        small_cart_threshold=99.0,
    ),
}

_FALLBACK_FEE_RULE = PlatformFeeRule(
    handling_fee=5.0,
    delivery_fee=25.0,
    free_delivery_threshold=199.0,
    small_cart_fee=20.0,
    small_cart_threshold=99.0,
)


def estimate_platform_fees(
    platform: str,
    subtotal: float,
    *,
    include_fees: bool = True,
    free_delivery: bool = False,
) -> PlatformFeeBreakdown:
    """Estimate handling, delivery, and small-cart surcharges for a platform cart."""
    rule = _DEFAULT_FEE_RULES.get(platform.lower(), _FALLBACK_FEE_RULE)
    if not include_fees or subtotal <= 0:
        return PlatformFeeBreakdown(
            handling_fee=0.0,
            delivery_fee=0.0,
            small_cart_fee=0.0,
            total_fees=0.0,
            free_delivery_threshold=rule.free_delivery_threshold,
            amount_for_free_delivery=0.0,
        )

    handling = rule.handling_fee
    qualifies_free_delivery = free_delivery or subtotal >= rule.free_delivery_threshold
    delivery = 0.0 if qualifies_free_delivery else rule.delivery_fee
    small_cart = rule.small_cart_fee if subtotal < rule.small_cart_threshold else 0.0
    amount_needed = (
        0.0 if qualifies_free_delivery else round(rule.free_delivery_threshold - subtotal, 2)
    )
    total_fees = round(handling + delivery + small_cart, 2)

    return PlatformFeeBreakdown(
        handling_fee=round(handling, 2),
        delivery_fee=round(delivery, 2),
        small_cart_fee=round(small_cart, 2),
        total_fees=total_fees,
        free_delivery_threshold=rule.free_delivery_threshold,
        amount_for_free_delivery=amount_needed,
    )


def _to_option(listing: ProductListing) -> BasketOption:
    return BasketOption(
        platform=listing.platform.value,
        title=listing.title,
        variant_text=listing.variant_text,
        selling_price=listing.selling_price,
        mrp=listing.mrp,
        price_per_base_unit=listing.price_per_base_unit,
        price_unit_label=listing.price_unit_label,
        deep_link=listing.deep_link,
        image_url=listing.image_url,
    )


def _pick_best(items: list[ProductListing], mode: BasketMode) -> ProductListing:
    if mode == "unit":
        unit_items = [i for i in items if i.price_per_base_unit is not None]
        if unit_items:
            return min(
                unit_items,
                key=lambda x: (x.price_per_base_unit, x.selling_price),
            )
    return min(items, key=lambda x: x.selling_price)


async def compare_basket(
    items: list[str],
    location: LocationContext,
    aggregator: PriceAggregator,
    settings: Settings,
    *,
    mode: BasketMode = "pack",
    use_cache: bool = True,
    include_fees: bool = True,
    free_delivery_platforms: list[str] | None = None,
    prefetched_comparisons: dict[str, CompareResponse] | None = None,
) -> BasketResponse:
    """Compare a multi-item grocery list for split-order vs. single-platform checkout."""
    started = time.perf_counter()

    cleaned_items: list[str] = []
    seen: set[str] = set()
    for raw in items:
        item = raw.strip()
        key = item.lower()
        if item and key not in seen:
            seen.add(key)
            cleaned_items.append(item)

    if not cleaned_items:
        raise ValueError("Provide at least one non-empty item name.")
    if len(cleaned_items) > 20:
        raise ValueError("Basket comparison supports up to 20 items per call.")

    free_delivery_set = {
        p.strip().lower() for p in (free_delivery_platforms or []) if p and p.strip()
    }

    prefetched_map = {
        k.strip().lower(): v
        for k, v in (prefetched_comparisons or {}).items()
        if k and k.strip()
    }

    async def _resolve_item(item: str):
        prefetched = prefetched_map.get(item.lower())
        if prefetched is not None:
            return prefetched
        return await aggregator.compare(
            item,
            location,
            limit_per_platform=10,
            use_cache=use_cache,
        )

    responses = await asyncio.gather(*[_resolve_item(item) for item in cleaned_items])

    enabled_plats = [
        Platform(p)
        for p in settings.enabled_platforms
        if p in Platform._value2member_map_
    ]
    platform_sums: dict[str, float] = {p.value: 0.0 for p in enabled_plats}
    platform_missing: dict[str, list[str]] = {p.value: [] for p in enabled_plats}
    split_sums: dict[str, float] = {}
    split_items: dict[str, list[str]] = {}

    item_breakdown: list[BasketItemResult] = []
    split_total = 0.0

    for item_name, resp in zip(cleaned_items, responses, strict=True):
        top_group = next(
            (g for g in resp.groups if any(i.in_stock for i in g.listings)),
            None,
        )
        if top_group is None:
            item_breakdown.append(BasketItemResult(query=item_name, found=False))
            for p in enabled_plats:
                platform_missing[p.value].append(item_name)
            continue

        in_stock = [i for i in top_group.listings if i.in_stock]
        chosen_best = _pick_best(in_stock, mode)
        split_total += chosen_best.selling_price

        chosen_plat = chosen_best.platform.value
        split_sums[chosen_plat] = split_sums.get(chosen_plat, 0.0) + chosen_best.selling_price
        split_items.setdefault(chosen_plat, []).append(item_name)

        platform_options: dict[str, BasketOption] = {}
        for p in enabled_plats:
            p_items = [i for i in in_stock if i.platform == p]
            if p_items:
                best_p = _pick_best(p_items, mode)
                platform_sums[p.value] += best_p.selling_price
                platform_options[p.value] = _to_option(best_p)
            else:
                platform_missing[p.value].append(item_name)

        item_breakdown.append(
            BasketItemResult(
                query=item_name,
                found=True,
                matched_title=top_group.canonical_title,
                best_option=_to_option(chosen_best),
                platform_options=platform_options,
            )
        )

    split_platform_carts: dict[str, SplitPlatformCart] = {}
    for pname, p_items in split_items.items():
        cart_subtotal = round(split_sums[pname], 2)
        cart_fees = estimate_platform_fees(
            pname,
            cart_subtotal,
            include_fees=include_fees,
            free_delivery=pname in free_delivery_set,
        )
        split_platform_carts[pname] = SplitPlatformCart(
            item_count=len(p_items),
            items=p_items,
            subtotal=cart_subtotal,
            fees=cart_fees,
            estimated_total=round(cart_subtotal + cart_fees.total_fees, 2),
        )

    split_order_total = round(split_total, 2)
    split_order_fees = round(
        sum(cart.fees.total_fees for cart in split_platform_carts.values()),
        2,
    )
    split_order_grand_total = round(split_order_total + split_order_fees, 2)

    single_platform_totals: dict[str, SinglePlatformBasket] = {}
    for p in enabled_plats:
        pname = p.value
        sub = round(platform_sums[pname], 2)
        fees = estimate_platform_fees(
            pname,
            sub,
            include_fees=include_fees,
            free_delivery=pname in free_delivery_set,
        )
        single_platform_totals[pname] = SinglePlatformBasket(
            subtotal=sub,
            fees=fees,
            estimated_total=round(sub + fees.total_fees, 2),
            missing_items=platform_missing[pname],
            complete_basket=len(platform_missing[pname]) == 0,
        )

    complete_platforms = [
        (pname, stats)
        for pname, stats in single_platform_totals.items()
        if stats.complete_basket
    ]

    best_single_platform: str | None = None
    best_single_total: float | None = None
    best_single_grand_total: float | None = None
    split_savings: float | None = None
    net_split_savings: float | None = None
    recommended_strategy: CheckoutStrategy | None = None

    if complete_platforms:
        best_single_platform, best_stats = min(
            complete_platforms,
            key=lambda pair: (
                pair[1].estimated_total if include_fees else pair[1].subtotal,
                pair[1].subtotal,
            ),
        )
        best_single_total = best_stats.subtotal
        best_single_grand_total = best_stats.estimated_total
        split_savings = round(max(0.0, best_single_total - split_order_total), 2)
        net_split_savings = round(best_single_grand_total - split_order_grand_total, 2)
        recommended_strategy = (
            "split"
            if (net_split_savings > 0 and len(split_platform_carts) > 1)
            else "single"
        )
    elif split_platform_carts:
        recommended_strategy = "split" if len(split_platform_carts) > 1 else "single"

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    return BasketResponse(
        location=location,
        adapter_mode="live" if (settings.adapter_mode == "live" or bool(prefetched_map)) else "mock",
        mode=mode,
        include_fees=include_fees,
        item_count=len(cleaned_items),
        split_order_total=split_order_total,
        split_order_fees=split_order_fees,
        split_order_grand_total=split_order_grand_total,
        split_platform_carts=split_platform_carts,
        best_single_platform=best_single_platform,
        best_single_total=best_single_total,
        best_single_grand_total=best_single_grand_total,
        split_savings=split_savings,
        net_split_savings=net_split_savings,
        recommended_strategy=recommended_strategy,
        items=item_breakdown,
        single_platform_totals=single_platform_totals,
        total_latency_ms=elapsed_ms,
    )