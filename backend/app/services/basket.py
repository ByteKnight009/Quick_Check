import asyncio
import time

from app.core.config import Settings
from app.schemas.basket import (
    BasketItemResult,
    BasketMode,
    BasketOption,
    BasketResponse,
    SinglePlatformBasket,
)
from app.schemas.product import LocationContext, Platform, ProductListing
from app.services.aggregator import PriceAggregator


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

    responses = await asyncio.gather(
        *[
            aggregator.compare(
                item,
                location,
                limit_per_platform=10,
                use_cache=use_cache,
            )
            for item in cleaned_items
        ]
    )

    enabled_plats = [
        Platform(p)
        for p in settings.enabled_platforms
        if p in Platform._value2member_map_
    ]
    platform_sums: dict[str, float] = {p.value: 0.0 for p in enabled_plats}
    platform_missing: dict[str, list[str]] = {p.value: [] for p in enabled_plats}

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

    single_platform_totals = {
        p.value: SinglePlatformBasket(
            subtotal=round(platform_sums[p.value], 2),
            missing_items=platform_missing[p.value],
            complete_basket=len(platform_missing[p.value]) == 0,
        )
        for p in enabled_plats
    }

    complete_platforms = [
        (pname, stats.subtotal)
        for pname, stats in single_platform_totals.items()
        if stats.complete_basket
    ]
    best_single_platform: str | None = None
    best_single_total: float | None = None
    split_savings: float | None = None
    if complete_platforms:
        best_single_platform, best_single_total = min(
            complete_platforms,
            key=lambda pair: pair[1],
        )
        split_savings = round(max(0.0, best_single_total - split_total), 2)

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    return BasketResponse(
        location=location,
        adapter_mode=settings.adapter_mode,
        mode=mode,
        item_count=len(cleaned_items),
        split_order_total=round(split_total, 2),
        best_single_platform=best_single_platform,
        best_single_total=best_single_total,
        split_savings=split_savings,
        items=item_breakdown,
        single_platform_totals=single_platform_totals,
        total_latency_ms=elapsed_ms,
    )
