import asyncio
import time
from collections.abc import Mapping, Sequence

from app.adapters.base import BaseAdapter
from app.core.cache import CacheService, build_search_key, normalize_query
from app.core.config import Settings, get_settings
from app.schemas.product import (
    CompareResponse,
    LocationContext,
    Platform,
    PlatformResult,
    ProductListing,
)
from app.services.matcher import group_listings


class PriceAggregator:
    """Concurrent fan-out search with geohash caching and cross-platform SKU grouping."""

    def __init__(
        self,
        adapters: Mapping[Platform, BaseAdapter],
        cache: CacheService,
        settings: Settings | None = None,
    ) -> None:
        self.adapters = dict(adapters)
        self.cache = cache
        self.settings = settings or get_settings()

    def _resolve_platforms(self, requested: Sequence[Platform] | None) -> list[Platform]:
        if requested is not None:
            resolved: list[Platform] = []
            for plat in requested:
                if plat in self.adapters and plat not in resolved:
                    resolved.append(plat)
            return resolved

        resolved = []
        for raw_name in self.settings.enabled_platforms:
            try:
                plat = Platform(raw_name.lower())
            except ValueError:
                continue
            if plat in self.adapters and plat not in resolved:
                resolved.append(plat)
        return resolved

    async def _fetch_platform(
        self,
        platform: Platform,
        query: str,
        location: LocationContext,
        *,
        limit: int,
        use_cache: bool,
    ) -> PlatformResult:
        bucket = location.geo_bucket(self.settings.geo_bucket_decimals)
        cache_key = build_search_key(platform.value, query, bucket)

        if use_cache:
            t0 = time.perf_counter()
            cached = await self.cache.get_json(cache_key)
            if cached is not None:
                parsed = PlatformResult.model_validate(cached)
                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                return parsed.model_copy(
                    update={
                        "items": parsed.items[:limit],
                        "cached": True,
                        "latency_ms": elapsed_ms,
                    }
                )

        upstream_limit = max(limit, 20) if use_cache else limit
        result = await self.adapters[platform].safe_search(
            query,
            location,
            limit=upstream_limit,
        )

        if use_cache and result.ok:
            ttl = (
                self.settings.cache_ttl_seconds
                if result.items
                else min(60, self.settings.cache_ttl_seconds)
            )
            await self.cache.set_json(
                cache_key,
                result.model_dump(mode="json"),
                ttl_seconds=ttl,
            )

        return result.model_copy(update={"items": result.items[:limit]})

    async def compare(
        self,
        query: str,
        location: LocationContext,
        *,
        platforms: Sequence[Platform] | None = None,
        limit_per_platform: int = 15,
        use_cache: bool = True,
    ) -> CompareResponse:
        started = time.perf_counter()
        cleaned_query = normalize_query(query)
        target_platforms = self._resolve_platforms(platforms)

        if not cleaned_query or not target_platforms:
            return CompareResponse(
                query=query.strip(),
                location=location,
                total_listings=0,
                groups=[],
                platform_statuses=[],
                total_latency_ms=int((time.perf_counter() - started) * 1000),
            )

        fetch_limit = max(1, min(limit_per_platform, 50))
        statuses = list(
            await asyncio.gather(
                *[
                    self._fetch_platform(
                        plat,
                        cleaned_query,
                        location,
                        limit=fetch_limit,
                        use_cache=use_cache,
                    )
                    for plat in target_platforms
                ]
            )
        )

        all_items: list[ProductListing] = []
        for status in statuses:
            if status.ok:
                all_items.extend(status.items)

        groups = group_listings(all_items, query=cleaned_query)
        return CompareResponse(
            query=query.strip(),
            location=location,
            total_listings=len(all_items),
            groups=groups,
            platform_statuses=statuses,
            total_latency_ms=int((time.perf_counter() - started) * 1000),
        )