import inspect
import time
from collections.abc import Callable
from typing import Any

from app.adapters import bigbasket, blinkit, flipkart_minutes, instamart, zepto
from app.core.cache import CacheService, build_search_key
from app.core.config import Settings
from app.schemas.ingest import RawPlatformPayload
from app.schemas.product import (
    CompareResponse,
    LocationContext,
    Platform,
    PlatformResult,
    ProductListing,
)
from app.services.matcher import group_listings


def _resolve_parser(platform: Platform) -> Callable[..., list[ProductListing]]:
    module_map = {
        Platform.BLINKIT: (blinkit, "parse_blinkit_payload"),
        Platform.ZEPTO: (zepto, "parse_zepto_payload"),
        Platform.INSTAMART: (instamart, "parse_instamart_payload"),
        Platform.BIGBASKET: (bigbasket, "parse_bigbasket_payload"),
        Platform.FLIPKART_MINUTES: (flipkart_minutes, "parse_flipkart_minutes_payload"),
    }
    mod, preferred = module_map[platform]
    fn = getattr(mod, preferred, None)
    if callable(fn):
        return fn
    for name, obj in inspect.getmembers(mod, inspect.isfunction):
        if name.startswith("parse_") and platform.value in name:
            return obj
    raise RuntimeError(f"No payload parser found for platform '{platform.value}'.")


def _invoke_parser(
    parser: Callable[..., list[ProductListing]],
    payload: Any,
    *,
    limit: int,
    store_id: str | None,
) -> list[ProductListing]:
    sig = inspect.signature(parser)
    kwargs: dict[str, Any] = {}
    if "limit" in sig.parameters:
        kwargs["limit"] = limit
    if "store_id" in sig.parameters and store_id is not None:
        kwargs["store_id"] = store_id
    return parser(payload, **kwargs)


def ingest_raw_payloads(
    query: str,
    location: LocationContext,
    payloads: list[RawPlatformPayload],
    *,
    limit_per_platform: int = 20,
) -> CompareResponse:
    """Parse browser-fetched raw platform payloads, normalize quantities, and cluster SKUs."""
    started = time.perf_counter()
    all_listings: list[ProductListing] = []
    platform_statuses: list[PlatformResult] = []

    for entry in payloads:
        t0 = time.perf_counter()
        try:
            parser = _resolve_parser(entry.platform)
            items = _invoke_parser(
                parser,
                entry.payload,
                limit=limit_per_platform,
                store_id=entry.store_id,
            )
            elapsed = entry.latency_ms or int((time.perf_counter() - t0) * 1000)
            all_listings.extend(items)
            platform_statuses.append(
                PlatformResult(
                    platform=entry.platform,
                    ok=True,
                    items=items,
                    latency_ms=elapsed,
                    cached=False,
                    error=None,
                )
            )
        except Exception as exc:  # noqa: BLE001 - isolate per-platform parse failures
            elapsed = entry.latency_ms or int((time.perf_counter() - t0) * 1000)
            platform_statuses.append(
                PlatformResult(
                    platform=entry.platform,
                    ok=False,
                    items=[],
                    latency_ms=elapsed,
                    cached=False,
                    error=str(exc),
                )
            )

    groups = group_listings(all_listings, query=query)
    total_ms = int((time.perf_counter() - started) * 1000)
    return CompareResponse(
        query=query,
        location=location,
        total_listings=len(all_listings),
        groups=groups,
        platform_statuses=platform_statuses,
        total_latency_ms=total_ms,
    )


async def cache_ingested_results(
    response: CompareResponse,
    *,
    cache: CacheService,
    settings: Settings,
) -> int:
    """Write successful, non-empty browser-ingested platform results into CacheService."""
    bucket = response.location.geo_bucket(settings.geo_bucket_decimals)
    cached_count = 0

    for status in response.platform_statuses:
        if not status.ok or not status.items:
            continue
        cache_key = build_search_key(
            status.platform.value,
            response.query,
            bucket,
        )
        await cache.set_json(
            cache_key,
            status.model_dump(mode="json"),
            ttl_seconds=settings.cache_ttl_seconds,
        )
        cached_count += 1

    return cached_count
