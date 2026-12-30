from dataclasses import dataclass
from typing import Any

from fastmcp import FastMCP

from app.adapters import build_adapters
from app.api.routes import resolve_location
from app.core.cache import CacheService
from app.core.config import Settings, get_settings
from app.core.http_client import QuickCheckHttpClient
from app.schemas.basket import BasketMode
from app.schemas.product import Platform
from app.services.aggregator import PriceAggregator
from app.services.basket import compare_basket

mcp = FastMCP("QuickCheck Price Aggregator")


@dataclass
class _RuntimeHolder:
    settings: Settings | None = None
    http: QuickCheckHttpClient | None = None
    cache: CacheService | None = None
    aggregator: PriceAggregator | None = None


_runtime = _RuntimeHolder()


def configure_runtime(
    settings: Settings,
    cache: CacheService,
    aggregator: PriceAggregator,
    http_client: QuickCheckHttpClient | None = None,
) -> None:
    """Bind the shared FastAPI lifespan runtime so REST and MCP reuse one cache/client."""
    _runtime.settings = settings
    _runtime.cache = cache
    _runtime.aggregator = aggregator
    _runtime.http = http_client


def reset_runtime() -> None:
    """Clear bound runtime references on app shutdown."""
    _runtime.settings = None
    _runtime.http = None
    _runtime.cache = None
    _runtime.aggregator = None


def _get_runtime() -> tuple[Settings, CacheService, PriceAggregator]:
    if (
        _runtime.settings is None
        or _runtime.cache is None
        or _runtime.aggregator is None
    ):
        settings = get_settings()
        http = QuickCheckHttpClient(settings)
        cache = CacheService(settings)
        adapters = build_adapters(http, mode=settings.adapter_mode)
        aggregator = PriceAggregator(adapters, cache, settings)
        configure_runtime(settings, cache, aggregator, http_client=http)
    assert _runtime.settings is not None
    assert _runtime.cache is not None
    assert _runtime.aggregator is not None
    return _runtime.settings, _runtime.cache, _runtime.aggregator


def _parse_platforms(platforms: list[str] | None) -> list[Platform] | None:
    if not platforms:
        return None
    parsed: list[Platform] = []
    valid = ", ".join(p.value for p in Platform)
    for raw in platforms:
        name = raw.strip().lower()
        try:
            plat = Platform(name)
        except ValueError as exc:
            raise ValueError(
                f"Unsupported platform '{raw}'. Valid options: {valid}."
            ) from exc
        if plat not in parsed:
            parsed.append(plat)
    return parsed


def _list_supported_platforms_impl() -> dict[str, Any]:
    settings, cache, _ = _get_runtime()
    return {
        "adapter_mode": settings.adapter_mode,
        "enabled_platforms": settings.enabled_platforms,
        "cache_backend": cache.backend_name,
        "default_location": {
            "lat": settings.default_lat,
            "lon": settings.default_lon,
            "pincode": settings.default_pincode,
        },
    }


async def _compare_prices_impl(
    query: str,
    lat: float | None = None,
    lon: float | None = None,
    pincode: str | None = None,
    platforms: list[str] | None = None,
    limit_per_platform: int = 10,
    *,
    use_cache: bool = True,
) -> dict[str, Any]:
    cleaned_q = query.strip()
    if not cleaned_q:
        raise ValueError("Query cannot be blank.")

    settings, _, aggregator = _get_runtime()
    location = resolve_location(settings, lat=lat, lon=lon, pincode=pincode)
    selected_platforms = _parse_platforms(platforms)
    resp = await aggregator.compare(
        cleaned_q,
        location,
        platforms=selected_platforms,
        limit_per_platform=limit_per_platform,
        use_cache=use_cache,
    )
    return resp.model_dump(mode="json")


async def _get_cheapest_basket_impl(
    items: list[str],
    lat: float | None = None,
    lon: float | None = None,
    pincode: str | None = None,
    mode: BasketMode = "pack",
    include_fees: bool = True,
    free_delivery_platforms: list[str] | None = None,
) -> dict[str, Any]:
    settings, _, aggregator = _get_runtime()
    location = resolve_location(settings, lat=lat, lon=lon, pincode=pincode)
    resp = await compare_basket(
        items,
        location,
        aggregator,
        settings,
        mode=mode,
        include_fees=include_fees,
        free_delivery_platforms=free_delivery_platforms,
    )
    return resp.model_dump(mode="json")


@mcp.tool()
def list_supported_platforms() -> dict[str, Any]:
    """List active quick-commerce platforms, adapter mode, cache backend, and default location."""
    return _list_supported_platforms_impl()


@mcp.tool()
async def compare_prices(
    query: str,
    lat: float | None = None,
    lon: float | None = None,
    pincode: str | None = None,
    platforms: list[str] | None = None,
    limit_per_platform: int = 10,
    *,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Compare normalized prices (total and per-100g/ml/pc) across Blinkit, Zepto, Instamart, BigBasket, and Flipkart Minutes."""
    return await _compare_prices_impl(
        query=query,
        lat=lat,
        lon=lon,
        pincode=pincode,
        platforms=platforms,
        limit_per_platform=limit_per_platform,
        use_cache=use_cache,
    )


@mcp.tool()
async def get_cheapest_basket(
    items: list[str],
    lat: float | None = None,
    lon: float | None = None,
    pincode: str | None = None,
    mode: BasketMode = "pack",
    include_fees: bool = True,
    free_delivery_platforms: list[str] | None = None,
) -> dict[str, Any]:
    """Compare a grocery list (up to 20 items): split-order vs. single-platform totals.

    Use mode='pack' for lowest pack price (default) or mode='unit' for lowest unit price.
    """
    return await _get_cheapest_basket_impl(
        items=items,
        lat=lat,
        lon=lon,
        pincode=pincode,
        mode=mode,
        include_fees=include_fees,
        free_delivery_platforms=free_delivery_platforms,
    )


if __name__ == "__main__":
    mcp.run()