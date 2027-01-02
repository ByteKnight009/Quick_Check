import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.schemas.location import LocationSuggestion

JsonFetcher = Callable[[str, dict[str, Any]], Awaitable[Any]]

_NOMINATIM_BASE = "https://nominatim.openstreetmap.org"
_PHOTON_SEARCH = "https://photon.komoot.io/api/"
_PHOTON_REVERSE = "https://photon.komoot.io/reverse"
_USER_AGENT = "QuickCheckPriceAggregator/1.0 (+https://quick-check-one.vercel.app)"
_INDIA_BBOX = "68.1,6.7,97.4,37.1"

_PINCODE_RE = re.compile(r"\b(\d{6})\b")
_PURE_PINCODE_RE = re.compile(r"^\d{6}$")

_CACHE_TTL_SEC = 86400.0
_CACHE_MAX_ITEMS = 256
_search_cache: dict[str, tuple[float, list[LocationSuggestion]]] = {}
_reverse_cache: dict[str, tuple[float, LocationSuggestion | None]] = {}


def clear_geocoder_cache() -> None:
    _search_cache.clear()
    _reverse_cache.clear()


def _fetch_json_sync(url: str, params: dict[str, Any]) -> Any:
    full_url = f"{url}?{urlencode(params)}" if params else url
    req = Request(
        full_url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "application/json",
            "Accept-Language": "en",
        },
    )
    with urlopen(req, timeout=8.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


async def _default_fetch_json(url: str, params: dict[str, Any]) -> Any:
    return await asyncio.to_thread(_fetch_json_sync, url, params)


def _extract_pincode(*values: str | None) -> str | None:
    for val in values:
        if not val:
            continue
        m = _PINCODE_RE.search(val)
        if m:
            return m.group(1)
    return None


def _pick_first(mapping: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        val = mapping.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _format_short_label(
    locality: str | None,
    city: str | None,
    state: str | None,
    fallback: str,
) -> str:
    parts: list[str] = []
    for candidate in (locality, city, state):
        if not candidate:
            continue
        if candidate == candidate.lower():
            candidate = candidate.title()
        if any(candidate.lower() == existing.lower() for existing in parts):
            continue
        parts.append(candidate)
        if len(parts) == 2:
            break
    if parts:
        return ", ".join(parts)
    short = ", ".join(seg.strip() for seg in fallback.split(",")[:2] if seg.strip())
    return short or fallback.strip()


def _parse_nominatim_item(item: dict[str, Any]) -> LocationSuggestion | None:
    try:
        lat = round(float(item["lat"]), 4)
        lon = round(float(item["lon"]), 4)
    except (KeyError, TypeError, ValueError):
        return None

    address = item.get("address") if isinstance(item.get("address"), dict) else {}
    display_name = str(item.get("display_name") or "").strip()
    name = str(item.get("name") or "").strip() or None

    locality = _pick_first(
        address,
        "suburb",
        "neighbourhood",
        "quarter",
        "residential",
        "hamlet",
        "village",
        "road",
        "amenity",
    ) or name
    city = _pick_first(
        address,
        "city",
        "town",
        "municipality",
        "state_district",
        "county",
    )
    state = _pick_first(address, "state")
    pincode = _extract_pincode(address.get("postcode"), display_name)

    label = _format_short_label(locality, city, state, display_name or f"{lat}, {lon}")
    if pincode and pincode not in label and len(label) < 32:
        label = f"{label} ({pincode})"

    return LocationSuggestion(
        id=f"custom-{lat:.4f}-{lon:.4f}",
        label=label,
        full_address=display_name or label,
        lat=lat,
        lon=lon,
        pincode=pincode,
        city=city,
        state=state,
    )


def _parse_photon_feature(feature: dict[str, Any]) -> LocationSuggestion | None:
    geom = feature.get("geometry") if isinstance(feature.get("geometry"), dict) else {}
    coords = geom.get("coordinates")
    if not isinstance(coords, list) or len(coords) < 2:
        return None
    try:
        lon = round(float(coords[0]), 4)
        lat = round(float(coords[1]), 4)
    except (TypeError, ValueError):
        return None

    props = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
    country = str(props.get("countrycode") or props.get("country") or "").lower()
    if country and country not in ("in", "india"):
        return None

    locality = _pick_first(props, "name", "district", "locality", "street")
    city = _pick_first(props, "city", "county")
    state = _pick_first(props, "state")
    pincode = _extract_pincode(props.get("postcode"))

    full_parts = [p for p in (locality, city, state, pincode, "India") if p]
    full_address = ", ".join(dict.fromkeys(full_parts))
    label = _format_short_label(locality, city, state, full_address or f"{lat}, {lon}")
    if pincode and pincode not in label and len(label) < 32:
        label = f"{label} ({pincode})"

    return LocationSuggestion(
        id=f"custom-{lat:.4f}-{lon:.4f}",
        label=label,
        full_address=full_address or label,
        lat=lat,
        lon=lon,
        pincode=pincode,
        city=city,
        state=state,
    )


def _dedupe_suggestions(
    suggestions: list[LocationSuggestion],
    limit: int,
) -> list[LocationSuggestion]:
    deduped: list[LocationSuggestion] = []
    seen_keys: set[tuple[str, float, float]] = set()
    for s in suggestions:
        key = (s.label.lower(), round(s.lat, 3), round(s.lon, 3))
        if key in seen_keys:
            continue
        seen_keys.add(key)
        deduped.append(s)
        if len(deduped) >= limit:
            break
    return deduped


def _prune_cache(cache: dict[str, Any]) -> None:
    if len(cache) >= _CACHE_MAX_ITEMS:
        oldest_key = next(iter(cache))
        cache.pop(oldest_key, None)


async def _fetch_nominatim_search(
    fetcher: JsonFetcher,
    query: str,
    limit: int,
) -> list[LocationSuggestion]:
    params: dict[str, Any] = {
        "format": "jsonv2",
        "addressdetails": 1,
        "countrycodes": "in",
        "limit": max(limit, 6),
    }
    if _PURE_PINCODE_RE.match(query):
        params["postalcode"] = query
    else:
        params["q"] = query

    payload = await fetcher(f"{_NOMINATIM_BASE}/search", params)
    if not isinstance(payload, list):
        return []

    parsed = [
        item for raw in payload if isinstance(raw, dict) and (item := _parse_nominatim_item(raw))
    ]
    if parsed or not _PURE_PINCODE_RE.match(query):
        return _dedupe_suggestions(parsed, limit)

    # Fallback if Nominatim postalcode index missed a valid Indian PIN
    params.pop("postalcode", None)
    params["q"] = f"{query}, India"
    payload2 = await fetcher(f"{_NOMINATIM_BASE}/search", params)
    if not isinstance(payload2, list):
        return []
    parsed2 = [
        item for raw in payload2 if isinstance(raw, dict) and (item := _parse_nominatim_item(raw))
    ]
    return _dedupe_suggestions(parsed2, limit)


async def _fetch_photon_search(
    fetcher: JsonFetcher,
    query: str,
    limit: int,
) -> list[LocationSuggestion]:
    payload = await fetcher(
        _PHOTON_SEARCH,
        {
            "q": query,
            "limit": max(limit * 2, 8),
            "lang": "en",
            "bbox": _INDIA_BBOX,
        },
    )
    features = payload.get("features") if isinstance(payload, dict) else None
    if not isinstance(features, list):
        return []
    parsed = [
        item
        for feat in features
        if isinstance(feat, dict) and (item := _parse_photon_feature(feat))
    ]
    return _dedupe_suggestions(parsed, limit)


async def search_locations(
    query: str,
    *,
    limit: int = 6,
    fetcher: JsonFetcher | None = None,
) -> list[LocationSuggestion]:
    """Search Indian localities, cities, landmarks, or 6-digit pincodes."""
    cleaned = " ".join(query.strip().split())
    if len(cleaned) < 2:
        return []

    cache_key = f"{cleaned.lower()}|{limit}"
    now = time.monotonic()
    cached = _search_cache.get(cache_key)
    if cached and (now - cached[0]) < _CACHE_TTL_SEC:
        return cached[1]

    fetch = fetcher or _default_fetch_json
    results: list[LocationSuggestion] = []
    try:
        results = await _fetch_nominatim_search(fetch, cleaned, limit)
    except (OSError, ValueError):
        results = []

    if not results:
        try:
            results = await _fetch_photon_search(fetch, cleaned, limit)
        except (OSError, ValueError):
            results = []

    if results:
        _prune_cache(_search_cache)
        _search_cache[cache_key] = (now, results)
    return results


async def _fetch_photon_reverse(
    fetcher: JsonFetcher,
    lat: float,
    lon: float,
) -> LocationSuggestion | None:
    payload = await fetcher(
        _PHOTON_REVERSE,
        {"lat": f"{lat:.4f}", "lon": f"{lon:.4f}", "lang": "en"},
    )
    features = payload.get("features") if isinstance(payload, dict) else None
    if not isinstance(features, list):
        return None
    for feat in features:
        if isinstance(feat, dict):
            parsed = _parse_photon_feature(feat)
            if parsed is not None:
                return parsed
    return None


async def reverse_geocode(
    lat: float,
    lon: float,
    *,
    fetcher: JsonFetcher | None = None,
) -> LocationSuggestion | None:
    """Resolve coordinates to an Indian locality label + pincode (Nominatim + Photon fallback)."""
    rlat = round(lat, 4)
    rlon = round(lon, 4)
    cache_key = f"{rlat:.4f},{rlon:.4f}"
    now = time.monotonic()
    cached = _reverse_cache.get(cache_key)
    if cached and (now - cached[0]) < _CACHE_TTL_SEC:
        return cached[1]

    fetch = fetcher or _default_fetch_json
    suggestion: LocationSuggestion | None = None
    try:
        payload = await fetch(
            f"{_NOMINATIM_BASE}/reverse",
            {
                "format": "jsonv2",
                "lat": f"{rlat:.4f}",
                "lon": f"{rlon:.4f}",
                "addressdetails": 1,
                "zoom": 16,
            },
        )
        if isinstance(payload, dict) and not payload.get("error"):
            suggestion = _parse_nominatim_item(payload)
    except (OSError, ValueError):
        suggestion = None

    if suggestion is None:
        try:
            suggestion = await _fetch_photon_reverse(fetch, rlat, rlon)
        except (OSError, ValueError):
            suggestion = None

    if suggestion is not None:
        suggestion = suggestion.model_copy(update={"id": "gps", "lat": rlat, "lon": rlon})
        _prune_cache(_reverse_cache)
        _reverse_cache[cache_key] = (now, suggestion)
    return suggestion
