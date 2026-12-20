import json
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from app.adapters._fixtures import search_mock_catalog
from app.adapters.base import BaseAdapter
from app.core.http_client import BotBlockedError, HttpClientError, QuickCheckHttpClient
from app.core.waf_session import WafSession, WafSessionManager
from app.schemas.product import LocationContext, Platform, ProductListing
from app.services.normalizer import normalize_listing

_ZEPTO_HOME_URL = "https://www.zepto.com/"
_ZEPTO_GET_PAGE_URL = "https://bff-gateway.zepto.com/lms/api/v2/get_page"
_ZEPTO_SEARCH_URL = "https://bff-gateway.zepto.com/search-federator-service/api/v1/search"
_ZEPTO_CDN_BASE = "https://cdn.zeptonow.com/production/"
_ZEPTO_APP_VERSION = "18.3.11"
_SLUG_RE = re.compile(r"[^a-z0-9]+")

_UOM_LABELS: dict[str, str] = {
    "GRAM": "g",
    "GMS": "g",
    "KILOGRAM": "kg",
    "MILLILITRE": "ml",
    "MILLILITER": "ml",
    "LITRE": "L",
    "LITER": "L",
    "PIECE": "pcs",
    "PIECES": "pcs",
    "PACK": "pack",
    "UNIT": "unit",
}


@dataclass(frozen=True, slots=True)
class _ZeptoStoreInfo:
    store_id: str
    secondary_store_ids: tuple[str, ...]
    expires_at: float

    @property
    def all_store_ids(self) -> list[str]:
        return [self.store_id, *self.secondary_store_ids]

    def is_expired(self) -> bool:
        return time.monotonic() >= self.expires_at


def _paise_to_inr(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if value < 0:
            return None
        return round(float(value) / 100.0, 2)
    return None


def _clean_str(value: Any) -> str | None:
    if isinstance(value, str):
        s = value.strip()
        return s or None
    return None


def _build_image_url(variant: dict[str, Any]) -> str | None:
    images = variant.get("images")
    if not isinstance(images, list) or not images:
        return None
    first = images[0]
    if not isinstance(first, dict):
        return None
    path = _clean_str(first.get("path"))
    if not path:
        return None
    if path.startswith(("http://", "https://")):
        return path
    return f"{_ZEPTO_CDN_BASE}{path.lstrip('/')}"


def _build_variant_text(variant: dict[str, Any]) -> str | None:
    formatted = _clean_str(variant.get("formattedPacksize"))
    if formatted:
        return formatted
    packsize = variant.get("packsize")
    uom = _clean_str(variant.get("unitOfMeasure"))
    if isinstance(packsize, (int, float)) and packsize > 0 and uom:
        unit_label = _UOM_LABELS.get(uom.upper(), uom.lower())
        size_str = str(int(packsize)) if float(packsize).is_integer() else str(packsize)
        return f"{size_str} {unit_label}"
    return None


def _build_web_url(title: str, pvid: str) -> str:
    slug = _SLUG_RE.sub("-", title.lower()).strip("-") or "product"
    return f"https://www.zepto.com/pn/{slug}/pvid/{pvid}"


def _parse_product_response(pr: dict[str, Any]) -> ProductListing | None:
    product = pr.get("product") if isinstance(pr.get("product"), dict) else {}
    variant = pr.get("productVariant") if isinstance(pr.get("productVariant"), dict) else {}

    title = _clean_str(product.get("name"))
    if not title:
        return None

    raw_id = variant.get("id") or pr.get("id") or pr.get("objectId")
    if raw_id is None or not str(raw_id).strip():
        return None
    product_id = str(raw_id).strip()

    selling_price = _paise_to_inr(pr.get("discountedSellingPrice"))
    if selling_price is None or selling_price == 0:
        alt_price = _paise_to_inr(pr.get("sellingPrice"))
        if alt_price is not None and alt_price > 0:
            selling_price = alt_price
    if selling_price is None:
        selling_price = _paise_to_inr(pr.get("price"))
    if selling_price is None:
        return None

    mrp = _paise_to_inr(pr.get("mrp"))
    if mrp is None or mrp == 0:
        mrp = _paise_to_inr(variant.get("mrp"))
    if mrp is not None and mrp < selling_price:
        mrp = selling_price

    brand = _clean_str(product.get("brand"))
    if not brand and isinstance(pr.get("brands"), list) and pr["brands"]:
        first_brand = pr["brands"][0]
        brand = _clean_str(first_brand.get("name") if isinstance(first_brand, dict) else first_brand)

    out_of_stock = bool(pr.get("outOfStock", False))
    is_active = bool(pr.get("isActive", True))
    avail_qty = pr.get("availableQuantity")
    has_qty = not isinstance(avail_qty, (int, float)) or avail_qty > 0
    in_stock = not out_of_stock and is_active and has_qty

    store_id = _clean_str(pr.get("storeId"))

    listing = ProductListing(
        platform=Platform.ZEPTO,
        product_id=product_id,
        title=title,
        brand=brand,
        variant_text=_build_variant_text(variant),
        mrp=mrp,
        selling_price=selling_price,
        in_stock=in_stock,
        deep_link=_build_web_url(title, product_id),
        image_url=_build_image_url(variant),
        store_id=store_id,
    )
    return normalize_listing(listing)


def parse_zepto_search_payload(
    payload: Any,
    *,
    limit: int = 20,
) -> list[ProductListing]:
    """Parse Zepto `/search-federator-service/api/v1/search` JSON into normalized ProductListings."""
    if not isinstance(payload, dict):
        raise HttpClientError("Zepto search response was not a JSON object.")

    layout = payload.get("layout")
    if not isinstance(layout, list):
        return []

    listings: list[ProductListing] = []
    seen_ids: set[str] = set()

    def _walk(node: Any) -> None:
        if len(listings) >= limit:
            return
        if isinstance(node, dict):
            pr = node.get("productResponse")
            if isinstance(pr, dict):
                parsed = _parse_product_response(pr)
                if parsed is not None and parsed.product_id not in seen_ids:
                    seen_ids.add(parsed.product_id)
                    listings.append(parsed)
                return
            for val in node.values():
                _walk(val)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(layout)
    return listings


class ZeptoAdapter(BaseAdapter):
    platform = Platform.ZEPTO

    def __init__(
        self,
        http_client: QuickCheckHttpClient,
        *,
        mode: Literal["mock", "live"] = "mock",
        waf_manager: WafSessionManager | None = None,
    ) -> None:
        super().__init__(http_client)
        self.mode = mode
        self.waf_manager = waf_manager or WafSessionManager()
        self._store_cache: dict[str, _ZeptoStoreInfo] = {}

    async def search(
        self,
        query: str,
        location: LocationContext,
        *,
        limit: int = 20,
    ) -> list[ProductListing]:
        if self.mode == "mock":
            return search_mock_catalog(self.platform, query, limit=limit)
        return await self._fetch_live(query, location, limit=limit)

    def _build_headers(
        self,
        session: WafSession,
        store: _ZeptoStoreInfo | None = None,
    ) -> dict[str, str]:
        device_id = session.cookies.get("device_id") or str(uuid.uuid4())
        session_id = session.cookies.get("session_id") or str(uuid.uuid4())
        req_id = str(uuid.uuid4())

        headers = {
            "accept": "application/json, text/plain, */*",
            "accept-language": "en-IN,en;q=0.9",
            "app_sub_platform": "WEB",
            "app_version": _ZEPTO_APP_VERSION,
            "appversion": _ZEPTO_APP_VERSION,
            "auth_from_cookie": "true",
            "auth_revamp_flow": "v2",
            "device_id": device_id,
            "deviceid": device_id,
            "marketplace_type": "SUPER_SAVER",
            "origin": "https://www.zepto.com",
            "platform": "WEB",
            "referer": "https://www.zepto.com/",
            "request_id": req_id,
            "requestid": req_id,
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "same-site",
            "session_id": session_id,
            "sessionid": session_id,
            "source": "DIRECT",
            "tenant": "ZEPTO",
            "user-agent": session.user_agent,
            "x-without-bearer": "true",
            "Cookie": session.cookie_header,
        }
        if store is not None:
            all_ids = store.all_store_ids
            headers["store_id"] = store.store_id
            headers["storeid"] = store.store_id
            headers["store_ids"] = ",".join(all_ids)
            headers["store_etas"] = json.dumps(
                dict.fromkeys(all_ids, -1),
                separators=(",", ":"),
            )
        return headers

    async def _resolve_store(
        self,
        session: WafSession,
        location: LocationContext,
    ) -> _ZeptoStoreInfo | None:
        bucket = location.geo_bucket(2)
        cached = self._store_cache.get(bucket)
        if cached is not None and not cached.is_expired():
            return cached

        payload = await self.http_client.get_json(
            _ZEPTO_GET_PAGE_URL,
            params={
                "latitude": location.lat,
                "longitude": location.lon,
                "page_type": "HOME",
                "version": "v2",
                "show_new_eta_banner": "true",
                "page_size": 3,
                "enforce_platform_type": "DESKTOP",
            },
            headers=self._build_headers(session),
        )
        ssr = payload.get("storeServiceableResponse") if isinstance(payload, dict) else None
        if not isinstance(ssr, dict) or not ssr.get("serviceable"):
            return None

        store_id = _clean_str(ssr.get("storeId"))
        if not store_id:
            return None

        raw_secondary = ssr.get("secondaryStoreIds")
        secondary = tuple(
            s.strip()
            for s in (raw_secondary if isinstance(raw_secondary, list) else [])
            if isinstance(s, str) and s.strip()
        )
        info = _ZeptoStoreInfo(
            store_id=store_id,
            secondary_store_ids=secondary,
            expires_at=time.monotonic() + 1800,
        )
        self._store_cache[bucket] = info
        return info

    async def _fetch_live(
        self,
        query: str,
        location: LocationContext,
        *,
        limit: int,
    ) -> list[ProductListing]:
        for attempt in range(2):
            session = await self.waf_manager.get_session(
                "zepto",
                bootstrap_url=_ZEPTO_HOME_URL,
                domain_substring="zepto",
                lat=location.lat,
                lon=location.lon,
                force_refresh=(attempt == 1),
            )
            try:
                store = await self._resolve_store(session, location)
                if store is None:
                    return []

                payload = await self.http_client.get_json(
                    _ZEPTO_SEARCH_URL,
                    params={
                        "query": query,
                        "mode": "SHOW_ALL_RESULTS",
                        "pageNumber": 0,
                    },
                    headers=self._build_headers(session, store=store),
                )
                return parse_zepto_search_payload(payload, limit=limit)
            except BotBlockedError:
                self.waf_manager.invalidate("zepto")
                if attempt == 1:
                    raise
        return []