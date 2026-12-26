import json
from typing import Any, Literal
from urllib.parse import quote

from app.adapters._fixtures import search_mock_catalog
from app.adapters.base import BaseAdapter
from app.core.http_client import BotBlockedError, HttpClientError, QuickCheckHttpClient
from app.core.waf_session import WafSession, WafSessionManager
from app.schemas.product import LocationContext, Platform, ProductListing
from app.services.normalizer import normalize_listing

_INSTAMART_HOME_URL = "https://www.swiggy.com/instamart"
_INSTAMART_SEARCH_URL = "https://www.swiggy.com/api/instamart/search/v2"
_INSTAMART_IMAGE_BASE = (
    "https://instamart-media-assets.swiggy.com/swiggy/image/upload/fl_lossy,f_auto,q_auto,h_600/"
)


def _clean_str(value: Any) -> str | None:
    if isinstance(value, str):
        s = value.strip()
        return s or None
    return None


def _parse_money(value: Any) -> float | None:
    """Parse Swiggy proto-style money dict ({units, nanos}) or plain numeric rupee value."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2) if value >= 0 else None
    if isinstance(value, str):
        try:
            parsed = float(value.strip())
            return round(parsed, 2) if parsed >= 0 else None
        except ValueError:
            return None
    if isinstance(value, dict):
        raw_units = value.get("units", 0)
        raw_nanos = value.get("nanos", 0)
        try:
            units = float(raw_units) if raw_units not in (None, "") else 0.0
            nanos = float(raw_nanos) if raw_nanos not in (None, "") else 0.0
        except (TypeError, ValueError):
            return None
        amount = units + (nanos / 1_000_000_000.0)
        return round(amount, 2) if amount >= 0 else None
    return None


def _build_image_url(variation: dict[str, Any], parent: dict[str, Any]) -> str | None:
    for container in (variation, parent):
        image_ids = container.get("imageIds") or container.get("images")
        if isinstance(image_ids, list):
            for entry in image_ids:
                raw = _clean_str(entry)
                if not raw:
                    continue
                if raw.startswith(("http://", "https://")):
                    return raw
                return f"{_INSTAMART_IMAGE_BASE}{raw.lstrip('/')}"
    return None


def _resolve_in_stock(variation: dict[str, Any], parent: dict[str, Any]) -> bool:
    inventory = variation.get("inventory")
    slot_info = variation.get("slotInfo")
    candidates = [
        inventory.get("inStock") if isinstance(inventory, dict) else None,
        variation.get("inStock"),
        variation.get("isAvail"),
        slot_info.get("isAvail") if isinstance(slot_info, dict) else None,
        parent.get("inStock"),
        parent.get("isAvail"),
    ]
    for flag in candidates:
        if isinstance(flag, bool):
            return flag
    return True


def _extract_raw_items(data: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cards = data.get("cards")
    if isinstance(cards, list):
        for card_wrap in cards:
            if not isinstance(card_wrap, dict):
                continue
            card_inner = card_wrap.get("card")
            if isinstance(card_inner, dict) and isinstance(card_inner.get("card"), dict):
                card_inner = card_inner["card"]
            if not isinstance(card_inner, dict):
                continue
            grid = card_inner.get("gridElements")
            if not isinstance(grid, dict):
                continue
            info_style = grid.get("infoWithStyle")
            if not isinstance(info_style, dict):
                continue
            card_items = info_style.get("items")
            if isinstance(card_items, list):
                items.extend(x for x in card_items if isinstance(x, dict))

    if items:
        return items

    # Defensive fallback for alternative widget layouts
    def _walk(obj: Any) -> None:
        if isinstance(obj, dict):
            if isinstance(obj.get("variations"), list) and (
                "displayName" in obj or "display_name" in obj or "productId" in obj
            ):
                items.append(obj)
                return
            for value in obj.values():
                _walk(value)
        elif isinstance(obj, list):
            for entry in obj:
                _walk(entry)

    _walk(data)
    return items


def parse_instamart_payload(
    payload: Any,
    *,
    limit: int = 20,
    store_id: str | None = None,
) -> list[ProductListing]:
    if not isinstance(payload, dict):
        raise HttpClientError("Unexpected non-object payload from Instamart search API.")

    top_status = payload.get("statusCode")
    if top_status in (403, 429):
        raise BotBlockedError(
            int(top_status),
            "Instamart application-layer anti-bot / rate-limit gate",
            _INSTAMART_SEARCH_URL,
        )

    data = payload.get("data")
    if isinstance(data, dict) and "cards" not in data and isinstance(data.get("data"), dict):
        data = data["data"]
    if not isinstance(data, dict):
        raise HttpClientError("Instamart search response missing 'data' object.")

    inner_status = data.get("statusCode")
    if inner_status in (403, 429):
        raise BotBlockedError(
            int(inner_status),
            "Instamart application-layer anti-bot / rate-limit gate",
            _INSTAMART_SEARCH_URL,
        )

    listings: list[ProductListing] = []
    seen_ids: set[str] = set()

    for item in _extract_raw_items(data):
        raw_variations = item.get("variations")
        if not isinstance(raw_variations, list) or not raw_variations:
            continue

        # Prefer primary listingVariant first when applying the result limit
        variations = sorted(
            (v for v in raw_variations if isinstance(v, dict)),
            key=lambda v: not bool(v.get("listingVariant")),
        )

        for var in variations:
            product_id = (
                _clean_str(var.get("skuId"))
                or _clean_str(var.get("spinId"))
                or _clean_str(item.get("productId"))
                or _clean_str(item.get("product_id"))
            )
            if not product_id or product_id in seen_ids:
                continue

            title = (
                _clean_str(var.get("displayName"))
                or _clean_str(item.get("displayName"))
                or _clean_str(var.get("display_name"))
                or _clean_str(item.get("display_name"))
            )
            if not title:
                continue

            price_obj = var.get("price") if isinstance(var.get("price"), dict) else {}
            mrp = _parse_money(price_obj.get("mrp"))
            selling_price = _parse_money(price_obj.get("offerPrice"))
            if selling_price is None or selling_price == 0:
                alt = _parse_money(price_obj.get("salePrice")) or _parse_money(
                    price_obj.get("offer_price")
                )
                if alt is not None and alt > 0:
                    selling_price = alt
            if selling_price is None:
                selling_price = mrp
            if selling_price is None:
                continue

            brand = (
                _clean_str(var.get("brandName"))
                or _clean_str(item.get("brand"))
                or _clean_str(var.get("brand"))
            )
            variant_text = _clean_str(var.get("quantityDescription")) or _clean_str(
                var.get("quantity")
            )
            link_id = (
                _clean_str(item.get("productId"))
                or _clean_str(var.get("spinId"))
                or product_id
            )
            item_store_id = (
                _clean_str(var.get("storeId"))
                or _clean_str(item.get("storeId"))
                or store_id
            )

            listing = ProductListing(
                platform=Platform.INSTAMART,
                product_id=product_id,
                title=title,
                brand=brand,
                variant_text=variant_text,
                mrp=mrp,
                selling_price=selling_price,
                in_stock=_resolve_in_stock(var, item),
                deep_link=f"https://www.swiggy.com/instamart/item/{link_id}",
                image_url=_build_image_url(var, item),
                store_id=item_store_id,
            )
            listings.append(normalize_listing(listing))
            seen_ids.add(product_id)

            if len(listings) >= limit:
                return listings

    return listings


class InstamartAdapter(BaseAdapter):
    platform = Platform.INSTAMART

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

    def _build_location_cookies(self, location: LocationContext) -> list[dict[str, Any]]:
        loc_payload = {
            "address": location.pincode or "",
            "area": "",
            "deliveryLocation": location.pincode or "",
            "id": "",
            "lat": location.lat,
            "lng": location.lon,
        }
        return [
            {
                "name": "userLocation",
                "value": quote(json.dumps(loc_payload)),
                "domain": ".swiggy.com",
                "path": "/",
            },
            {
                "name": "lat",
                "value": str(location.lat),
                "domain": ".swiggy.com",
                "path": "/",
            },
            {
                "name": "lng",
                "value": str(location.lon),
                "domain": ".swiggy.com",
                "path": "/",
            },
        ]

    async def _get_session(
        self,
        location: LocationContext,
        *,
        force_refresh: bool = False,
    ) -> WafSession:
        session_key = f"instamart:{location.geo_bucket(2)}"
        return await self.waf_manager.get_session(
            session_key,
            bootstrap_url=_INSTAMART_HOME_URL,
            domain_substring="swiggy",
            extra_cookies=self._build_location_cookies(location),
            lat=location.lat,
            lon=location.lon,
            wait_cookie_name="aws-waf-token",
            force_refresh=force_refresh,
        )

    async def _search_once(
        self,
        query: str,
        session: WafSession,
        *,
        limit: int,
    ) -> list[ProductListing]:
        params = {
            "offset": "0",
            "ageConsent": "false",
            "voiceSearchTrackingId": "",
            "storeId": session.cookies.get("strId", ""),
            "primaryStoreId": session.cookies.get("strId", ""),
            "secondaryStoreId": "",
        }
        body = {
            "facets": [],
            "sortAttribute": "",
            "query": query,
            "search_results_offset": "0",
            "page_type": "INSTAMART_SEARCH_PAGE",
            "is_pre_search_tag": False,
        }
        headers = {
            "Accept": "*/*",
            "Origin": "https://www.swiggy.com",
            "Referer": f"https://www.swiggy.com/instamart/search?custom_back=true&query={quote(query)}",
            "User-Agent": session.user_agent,
            "Cookie": session.cookie_header,
        }
        payload = await self.http_client.post_json(
            _INSTAMART_SEARCH_URL,
            params=params,
            headers=headers,
            json_body=body,
        )
        return parse_instamart_payload(
            payload,
            limit=limit,
            store_id=_clean_str(session.cookies.get("strId")),
        )

    async def _fetch_live(
        self,
        query: str,
        location: LocationContext,
        *,
        limit: int,
    ) -> list[ProductListing]:
        session_key = f"instamart:{location.geo_bucket(2)}"
        session = await self._get_session(location, force_refresh=False)
        try:
            return await self._search_once(query, session, limit=limit)
        except (BotBlockedError, json.JSONDecodeError) as exc:
            if isinstance(exc, BotBlockedError) and exc.status_code == 429:
                raise
            self.waf_manager.invalidate(session_key)
            refreshed = await self._get_session(location, force_refresh=True)
            return await self._search_once(query, refreshed, limit=limit)