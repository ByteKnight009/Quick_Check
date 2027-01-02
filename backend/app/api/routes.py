import os
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel

from app.core.cache import CacheService
from app.core.config import Settings
from app.schemas.basket import BasketRequest, BasketResponse
from app.schemas.ingest import IngestCompareRequest
from app.schemas.location import LocationSearchResponse, LocationSuggestion
from app.schemas.product import CompareResponse, LocationContext, Platform
from app.services.aggregator import PriceAggregator
from app.services.basket import compare_basket
from app.services.geocoder import reverse_geocode, search_locations
from app.services.ingest import cache_ingested_results, ingest_raw_payloads

router = APIRouter()


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    app: str
    env: str
    adapter_mode: Literal["mock", "live"]
    cache_backend: str
    enabled_platforms: list[str]


class PlatformsResponse(BaseModel):
    adapter_mode: Literal["mock", "live"]
    enabled_platforms: list[str]


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_cache(request: Request) -> CacheService:
    return request.app.state.cache


def get_aggregator(request: Request) -> PriceAggregator:
    return request.app.state.aggregator


def resolve_location(
    settings: Settings,
    lat: float | None = None,
    lon: float | None = None,
    pincode: str | None = None,
) -> LocationContext:
    """Validate coordinates/pincode and fall back to configured defaults."""
    if (lat is None) != (lon is None):
        raise ValueError("Provide both 'lat' and 'lon', or omit both to use defaults.")

    if lat is not None and lon is not None:
        return LocationContext(lat=lat, lon=lon, pincode=pincode)

    return LocationContext(
        lat=settings.default_lat,
        lon=settings.default_lon,
        pincode=pincode or settings.default_pincode,
    )


@router.get("/health", response_model=HealthResponse, tags=["system"])
def health(
    settings: Annotated[Settings, Depends(get_app_settings)],
    cache: Annotated[CacheService, Depends(get_cache)],
) -> HealthResponse:
    return HealthResponse(
        app=settings.app_name,
        env=settings.app_env,
        adapter_mode=settings.adapter_mode,
        cache_backend=cache.backend_name,
        enabled_platforms=settings.enabled_platforms,
    )


@router.get("/platforms", response_model=PlatformsResponse, tags=["system"])
def list_platforms(
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> PlatformsResponse:
    return PlatformsResponse(
        adapter_mode=settings.adapter_mode,
        enabled_platforms=settings.enabled_platforms,
    )


@router.get("/compare", response_model=CompareResponse, tags=["compare"])
async def compare_products(
    q: Annotated[str, Query(min_length=1, max_length=120, description="Product search query")],
    aggregator: Annotated[PriceAggregator, Depends(get_aggregator)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    lat: Annotated[float | None, Query(ge=-90.0, le=90.0)] = None,
    lon: Annotated[float | None, Query(ge=-180.0, le=180.0)] = None,
    pincode: Annotated[str | None, Query(pattern=r"^\d{6}$")] = None,
    platforms: Annotated[
        list[Platform] | None,
        Query(description="Repeat param to filter, e.g. ?platforms=blinkit&platforms=zepto"),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 15,
    use_cache: Annotated[bool, Query()] = True,
) -> CompareResponse:
    cleaned_q = q.strip()
    if not cleaned_q:
        raise HTTPException(status_code=422, detail="Query parameter 'q' cannot be blank.")

    try:
        location = resolve_location(settings, lat=lat, lon=lon, pincode=pincode)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return await aggregator.compare(
        cleaned_q,
        location,
        platforms=platforms,
        limit_per_platform=limit,
        use_cache=use_cache,
    )


@router.post("/basket", response_model=BasketResponse, tags=["compare"])
async def compare_grocery_basket(
    body: BasketRequest,
    aggregator: Annotated[PriceAggregator, Depends(get_aggregator)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> BasketResponse:
    try:
        location = resolve_location(
            settings,
            lat=body.lat,
            lon=body.lon,
            pincode=body.pincode,
        )
        return await compare_basket(
            body.items,
            location,
            aggregator,
            settings,
            mode=body.mode,
            use_cache=body.use_cache,
            include_fees=body.include_fees,
            free_delivery_platforms=body.free_delivery_platforms,
            prefetched_comparisons=body.prefetched_comparisons,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/ingest/compare", response_model=CompareResponse, tags=["ingest"])
async def ingest_browser_payloads(
    body: IngestCompareRequest,
    settings: Annotated[Settings, Depends(get_app_settings)],
    cache: Annotated[CacheService, Depends(get_cache)],
) -> CompareResponse:
    location = resolve_location(
        settings,
        lat=body.lat,
        lon=body.lon,
        pincode=body.pincode,
    )
    response = ingest_raw_payloads(
        body.query.strip(),
        location,
        body.payloads,
        limit_per_platform=body.limit_per_platform,
    )
    if not os.getenv("VERCEL"):
        await cache_ingested_results(response, cache=cache, settings=settings)
    return response


@router.get("/locations/search", response_model=LocationSearchResponse, tags=["locations"])
async def search_indian_locations(
    q: Annotated[str, Query(min_length=2, max_length=120, description="Area, city, or 6-digit pincode")],
    limit: Annotated[int, Query(ge=1, le=10)] = 6,
) -> LocationSearchResponse:
    results = await search_locations(q, limit=limit)
    return LocationSearchResponse(query=q.strip(), results=results)


@router.get("/locations/reverse", response_model=LocationSuggestion, tags=["locations"])
async def reverse_indian_location(
    lat: Annotated[float, Query(ge=-90.0, le=90.0)],
    lon: Annotated[float, Query(ge=-180.0, le=180.0)],
) -> LocationSuggestion:
    suggestion = await reverse_geocode(lat, lon)
    if suggestion is not None:
        return suggestion
    rlat = round(lat, 4)
    rlon = round(lon, 4)
    fallback_label = f"My GPS ({rlat}, {rlon})"
    return LocationSuggestion(
        id="gps",
        label=fallback_label,
        full_address=fallback_label,
        lat=rlat,
        lon=rlon,
    )
