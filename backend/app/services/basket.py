import asyncio
import time
from dataclasses import dataclass
from itertools import combinations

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


# Reported Indian quick-commerce baseline fee estimates (INR, Dec 2026; excludes surge/rain)
_DEFAULT_FEE_RULES: dict[str, PlatformFeeRule] = {
    Platform.BLINKIT.value: PlatformFeeRule(
        handling_fee=13.0,
        delivery_fee=35.0,
        free_delivery_threshold=199.0,
        small_cart_fee=20.0,
        small_cart_threshold=99.0,
    ),
    Platform.ZEPTO.value: PlatformFeeRule(
        handling_fee=13.0,
        delivery_fee=30.0,
        free_delivery_threshold=199.0,
        small_cart_fee=20.0,
        small_cart_threshold=99.0,
    ),
    Platform.INSTAMART.value: PlatformFeeRule(
        handling_fee=13.68,
        delivery_fee=36.0,
        free_delivery_threshold=199.0,
        small_cart_fee=15.0,
        small_cart_threshold=99.0,
    ),
    Platform.BIGBASKET.value: PlatformFeeRule(
        handling_fee=6.0,
        delivery_fee=25.0,
        free_delivery_threshold=199.0,
        small_cart_fee=15.0,
        small_cart_threshold=99.0,
    ),
    Platform.FLIPKART_MINUTES.value: PlatformFeeRule(
        handling_fee=8.0,
        delivery_fee=25.0,
        free_delivery_threshold=199.0,
        small_cart_fee=15.0,
        small_cart_threshold=99.0,
    ),
}

_FALLBACK_FEE_RULE = PlatformFeeRule(
    handling_fee=12.0,
    delivery_fee=30.0,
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


def _listing_mode_key(item: ProductListing, mode: BasketMode) -> tuple[float, float]:
    unit_val = item.price_per_base_unit if item.price_per_base_unit is not None else float("inf")
    if mode == "unit" and item.price_per_base_unit is not None:
        return (round(item.price_per_base_unit, 2), round(item.selling_price, 2))
    return (round(item.selling_price, 2), round(unit_val, 2))


def _option_mode_key(opt: BasketOption, mode: BasketMode) -> tuple[float, float]:
    unit_val = opt.price_per_base_unit if opt.price_per_base_unit is not None else float("inf")
    if mode == "unit" and opt.price_per_base_unit is not None:
        return (round(opt.price_per_base_unit, 2), round(opt.selling_price, 2))
    return (round(opt.selling_price, 2), round(unit_val, 2))


def _pick_best(items: list[ProductListing], mode: BasketMode) -> ProductListing:
    if mode == "unit":
        unit_items = [i for i in items if i.price_per_base_unit is not None]
        if unit_items:
            return min(unit_items, key=lambda x: _listing_mode_key(x, "unit"))
    return min(items, key=lambda x: _listing_mode_key(x, "pack"))


def _pack_size(item: ProductListing) -> float | None:
    if item.quantity_value is not None and item.quantity_value > 0:
        return float(item.quantity_value)
    if item.price_per_base_unit is not None and item.price_per_base_unit > 0:
        return item.selling_price / item.price_per_base_unit
    return None


def _pick_for_platform(
    p_items: list[ProductListing],
    ref_best: ProductListing,
    mode: BasketMode,
) -> ProductListing:
    """Prefer a pack size matching ref_best (+/-15%) when carried, else mode best."""
    ref_size = _pack_size(ref_best)
    if ref_size is not None and ref_size > 0:
        same_pack = []
        for item in p_items:
            if item.quantity_unit != ref_best.quantity_unit:
                continue
            item_size = _pack_size(item)
            if item_size is not None and abs(item_size - ref_size) / ref_size <= 0.15:
                same_pack.append(item)
        if same_pack:
            return _pick_best(same_pack, mode)
    return _pick_best(p_items, mode)


def _effective_item_price(
    opt: BasketOption,
    opt_size: float | None,
    ref_size: float | None,
    mode: BasketMode,
) -> float:
    """Scale mismatched pack sizes to ref_size in unit mode so smaller packs can't fake savings."""
    if mode != "unit" or ref_size is None or opt_size is None or ref_size <= 0 or opt_size <= 0:
        return opt.selling_price
    if abs(opt_size - ref_size) / ref_size <= 0.15:
        return opt.selling_price
    return round(opt.selling_price * (ref_size / opt_size), 2)


def _assign_subset_carts(
    subset: tuple[str, ...],
    found_rows: list[
        tuple[str, dict[str, BasketOption], float | None, dict[str, float | None]]
    ],
    *,
    mode: BasketMode,
    include_fees: bool,
    free_delivery_set: set[str],
    preferred_platform: str | None,
) -> tuple[dict[str, list[str]], dict[str, float], float, float, float, float]:
    """Assign each found item to a platform in subset, consolidating ties to minimize fees."""
    sums: dict[str, float] = {p: 0.0 for p in subset}
    eq_sums: dict[str, float] = {p: 0.0 for p in subset}
    items_by_plat: dict[str, list[str]] = {p: [] for p in subset}
    tied_rows: list[
        tuple[str, dict[str, BasketOption], float | None, dict[str, float | None], list[str]]
    ] = []

    for item_name, opts, ref_size, opt_sizes in found_rows:
        avail = [(p, opts[p]) for p in subset if p in opts]
        best_key = min(_option_mode_key(opt, mode) for _, opt in avail)
        tied_plats = [p for p, opt in avail if _option_mode_key(opt, mode) == best_key]

        if len(tied_plats) == 1:
            winner = tied_plats[0]
            sums[winner] += opts[winner].selling_price
            eq_sums[winner] += _effective_item_price(
                opts[winner], opt_sizes.get(winner), ref_size, mode
            )
            items_by_plat[winner].append(item_name)
        else:
            tied_rows.append((item_name, opts, ref_size, opt_sizes, tied_plats))

    # Place larger tied items first so they efficiently clear free-delivery / small-cart thresholds
    tied_rows.sort(
        key=lambda row: max(row[1][p].selling_price for p in row[4]),
        reverse=True,
    )

    def _subset_fee_total(cur_sums: dict[str, float]) -> float:
        return round(
            sum(
                estimate_platform_fees(
                    p,
                    round(sub, 2),
                    include_fees=include_fees,
                    free_delivery=p in free_delivery_set,
                ).total_fees
                for p, sub in cur_sums.items()
                if sub > 0
            ),
            2,
        )

    for item_name, opts, ref_size, opt_sizes, tied_plats in tied_rows:
        best_p = tied_plats[0]
        best_score: tuple[float, float, int, int, float] | None = None
        for p in tied_plats:
            trial_sums = dict(sums)
            trial_sums[p] += opts[p].selling_price
            trial_eq = sum(eq_sums.values()) + _effective_item_price(
                opts[p], opt_sizes.get(p), ref_size, mode
            )
            trial_fees = _subset_fee_total(trial_sums)
            trial_metric = round(trial_eq + trial_fees, 2)
            # Minimize size-equivalent grand total & fees; consolidate onto existing/preferred cart
            score = (
                trial_metric,
                trial_fees,
                0 if len(items_by_plat[p]) > 0 else 1,
                0 if p == preferred_platform else 1,
                -sums[p],
            )
            if best_score is None or score < best_score:
                best_score = score
                best_p = p
        sums[best_p] += opts[best_p].selling_price
        eq_sums[best_p] += _effective_item_price(
            opts[best_p], opt_sizes.get(best_p), ref_size, mode
        )
        items_by_plat[best_p].append(item_name)

    used_items = {p: lst for p, lst in items_by_plat.items() if lst}
    used_sums = {p: round(sums[p], 2) for p in used_items}
    item_total = round(sum(used_sums.values()), 2)
    eq_item_total = round(sum(eq_sums.values()), 2)
    fee_total = _subset_fee_total(used_sums)
    grand_total = round(item_total + fee_total, 2)
    eq_grand_total = round(eq_item_total + fee_total, 2)
    return used_items, used_sums, item_total, fee_total, grand_total, eq_grand_total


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
    """Compare a multi-item grocery list for fee-optimal split vs. single-platform checkout."""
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
            limit_per_platform=20,
            use_cache=use_cache,
        )

    responses = await asyncio.gather(*[_resolve_item(item) for item in cleaned_items])

    enabled_plats = [
        Platform(p)
        for p in settings.enabled_platforms
        if p in Platform._value2member_map_
    ]
    # Also include any platform returned in prefetched bridge comparisons (e.g. bigbasket)
    for resp in responses:
        for st in resp.platform_statuses:
            if st.platform not in enabled_plats:
                enabled_plats.append(st.platform)
        for grp in resp.groups:
            for lst in grp.listings:
                if lst.platform not in enabled_plats:
                    enabled_plats.append(lst.platform)

    platform_sums: dict[str, float] = {p.value: 0.0 for p in enabled_plats}
    platform_eq_sums: dict[str, float] = {p.value: 0.0 for p in enabled_plats}
    platform_missing: dict[str, list[str]] = {p.value: [] for p in enabled_plats}

    raw_rows: list[
        tuple[
            str,
            bool,
            str | None,
            dict[str, BasketOption],
            float | None,
            dict[str, float | None],
        ]
    ] = []

    for item_name, resp in zip(cleaned_items, responses, strict=True):
        top_group = next(
            (g for g in resp.groups if any(i.in_stock for i in g.listings)),
            None,
        )
        if top_group is None:
            raw_rows.append((item_name, False, None, {}, None, {}))
            for p in enabled_plats:
                platform_missing[p.value].append(item_name)
            continue

        in_stock = [i for i in top_group.listings if i.in_stock]
        ref_best = _pick_best(in_stock, mode)
        ref_size = _pack_size(ref_best)

        platform_options: dict[str, BasketOption] = {}
        opt_sizes: dict[str, float | None] = {}
        for p in enabled_plats:
            p_items = [i for i in in_stock if i.platform == p]
            if p_items:
                best_p = _pick_for_platform(p_items, ref_best, mode)
                opt = _to_option(best_p)
                o_size = _pack_size(best_p)
                platform_sums[p.value] += opt.selling_price
                platform_eq_sums[p.value] += _effective_item_price(
                    opt, o_size, ref_size, mode
                )
                platform_options[p.value] = opt
                opt_sizes[p.value] = o_size
            else:
                platform_missing[p.value].append(item_name)

        raw_rows.append(
            (item_name, True, top_group.canonical_title, platform_options, ref_size, opt_sizes)
        )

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

    if complete_platforms:
        best_single_platform, best_stats = min(
            complete_platforms,
            key=lambda pair: (
                round(
                    platform_eq_sums[pair[0]]
                    + (pair[1].fees.total_fees if include_fees else 0.0),
                    2,
                ),
                pair[1].estimated_total if include_fees else pair[1].subtotal,
                pair[1].subtotal,
            ),
        )
        best_single_total = best_stats.subtotal
        best_single_grand_total = best_stats.estimated_total

    # Exact subset search across all non-empty platform combinations covering found items
    found_rows = [
        (item_name, opts, ref_size, opt_sizes)
        for item_name, found, _, opts, ref_size, opt_sizes in raw_rows
        if found and opts
    ]
    active_plats = [
        p.value
        for p in enabled_plats
        if any(p.value in opts for _, opts, _, _ in found_rows)
    ]

    best_assignment: (
        tuple[dict[str, list[str]], dict[str, float], float, float, float, float] | None
    ) = None
    best_assignment_rank: tuple[float, int, float, int] | None = None

    if found_rows and active_plats:
        for size in range(1, len(active_plats) + 1):
            for subset in combinations(active_plats, size):
                subset_set = set(subset)
                if not all(any(p in subset_set for p in opts) for _, opts, _, _ in found_rows):
                    continue
                assigned = _assign_subset_carts(
                    subset,
                    found_rows,
                    mode=mode,
                    include_fees=include_fees,
                    free_delivery_set=free_delivery_set,
                    preferred_platform=best_single_platform,
                )
                used_items, _, item_tot, _, _, eq_grand_tot = assigned
                # Minimize size-equivalent total spend first, then fewest apps, then subtotal
                rank = (
                    eq_grand_tot,
                    len(used_items),
                    item_tot,
                    0 if (len(used_items) == 1 and best_single_platform in used_items) else 1,
                )
                if best_assignment_rank is None or rank < best_assignment_rank:
                    best_assignment_rank = rank
                    best_assignment = assigned

    split_platform_carts: dict[str, SplitPlatformCart] = {}
    if best_assignment is not None:
        (
            used_items,
            used_sums,
            split_order_total,
            split_order_fees,
            split_order_grand_total,
            _,
        ) = best_assignment
        for pname, p_items in used_items.items():
            cart_subtotal = used_sums[pname]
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
    else:
        split_order_total = 0.0
        split_order_fees = 0.0
        split_order_grand_total = 0.0

    # Preferred platform for breaking table "Best Pick" ties consistently with the winning cart
    primary_cart_plat = best_single_platform
    if split_platform_carts:
        primary_cart_plat = max(
            split_platform_carts.items(),
            key=lambda kv: (kv[1].item_count, kv[1].subtotal),
        )[0]

    item_breakdown: list[BasketItemResult] = []
    for item_name, found, canonical_title, platform_options, _, _ in raw_rows:
        if not found or not platform_options:
            item_breakdown.append(BasketItemResult(query=item_name, found=False))
            continue

        best_key = min(_option_mode_key(opt, mode) for opt in platform_options.values())
        tied_opts = [
            opt for opt in platform_options.values() if _option_mode_key(opt, mode) == best_key
        ]
        chosen_opt = next(
            (opt for opt in tied_opts if opt.platform == primary_cart_plat),
            next(
                (opt for opt in tied_opts if opt.platform in split_platform_carts),
                tied_opts[0],
            ),
        )
        item_breakdown.append(
            BasketItemResult(
                query=item_name,
                found=True,
                matched_title=canonical_title,
                best_option=chosen_opt,
                platform_options=platform_options,
            )
        )

    split_savings: float | None = None
    net_split_savings: float | None = None
    recommended_strategy: CheckoutStrategy | None = None

    if complete_platforms and best_single_total is not None and best_single_grand_total is not None:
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
