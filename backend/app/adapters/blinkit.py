import re
from typing import Any, Literal
from urllib.parse import quote_plus

from app.adapters._fixtures import search_mock_catalog
from app.adapters.base import BaseAdapter
from app.core.http_client import HttpClientError, QuickCheckHttpClient
from app.schemas.product import LocationContext, Platform, ProductListing
from app.services.normalizer import normalize_listing

_BLINKIT_SEARCH_URL = "https://blinkit.com/v1/layout/search"
_PRICE_RE = re.compile(r"(\d+(?:,\d+)*(?:\.\d+)?)")
_ETA_MIN_RE = re.compile(r"(\d+)\s*min", re.IGNORECASE)
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _extract_text(value: Any) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    if isinstance(value, dict):
        text = value.get("text")
        if isinstance(text, str):
            cleaned = text.strip()
            return cleaned or None
    return None


def _to_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        m = _PRICE_RE.search(value)
        if m:
            return float(m.group(1).replace(",", ""))
    return None


def _to_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _extract_eta_mins(node: dict[str, Any]) -> int | None:
    eta_tag = node.get("eta_tag")
    if not isinstance(eta_tag, dict):
        return None
    for key in ("title", "subtitle", "text"):
        txt = _extract_text(eta_tag.get(key))
        if txt:
            m = _ETA_MIN_RE.search(txt)
            if m:
                return int(m.group(1))
    return None


def _build_web_url(title: str, product_id: str) -> str:
    slug = _SLUG_RE.sub("-", title.lower()).strip("-") or "product"
    return f"https://blinkit.com/prn/{slug}/prid/{product_id}"


def _extract_cart_item(node: dict[str, Any]) -> dict[str, Any]:
    atc = node.get("atc_action")
    if not isinstance(atc, dict):
        return {}
    add_to_cart = atc.get("add_to_cart")
    if not isinstance(add_to_cart, dict):
        return {}
    cart_item = add_to_cart.get("cart_item")
    return cart_item if isinstance(cart_item, dict) else {}


def _is_product_card(node: dict[str, Any]) -> bool:
    if _extract_cart_item(node):
        return True
    has_name = _extract_text(node.get("display_name")) or _extract_text(node.get("name"))
    has_price = "normal_price" in node or "mrp" in node
    return bool(has_name and has_price)


def _parse_product_card(node: dict[str, Any]) -> ProductListing | None:
    cart_item = _extract_cart_item(node)
    identity = node.get("identity") if isinstance(node.get("identity"), dict) else {}

    raw_id = cart_item.get("product_id") or node.get("product_id") or identity.get("id")
    if raw_id is None or not str(raw_id).strip():
        return None
    product_id = str(raw_id).strip()

    title = (
        _extract_text(node.get("display_name"))
        or _extract_text(node.get("name"))
        or _extract_text(cart_item.get("display_name"))
        or _extract_text(cart_item.get("product_name"))
    )
    if not title:
        return None

    selling_price = _to_float(cart_item.get("price"))
    if selling_price is None:
        selling_price = _to_float(_extract_text(node.get("normal_price")))
    if selling_price is None or selling_price < 0:
        return None

    mrp = _to_float(cart_item.get("mrp"))
    if mrp is None:
        mrp = _to_float(_extract_text(node.get("mrp")))
    if mrp is not None and mrp < selling_price:
        mrp = selling_price

    brand = _extract_text(cart_item.get("brand")) or _extract_text(node.get("brand_name"))
    variant_text = _extract_text(node.get("variant")) or _extract_text(cart_item.get("unit"))

    is_sold_out = bool(node.get("is_sold_out", False))
    state = str(node.get("product_state") or "").lower()
    inventory = _to_int(cart_item.get("inventory"))
    if inventory is None:
        inventory = _to_int(node.get("inventory"))
    in_stock = (
        not is_sold_out
        and state not in {"out_of_stock", "sold_out", "unavailable"}
        and (inventory is None or inventory > 0)
    )

    image_obj = node.get("image") if isinstance(node.get("image"), dict) else {}
    image_url = _extract_text(cart_item.get("image_url")) or _extract_text(image_obj.get("url"))

    raw_store = cart_item.get("merchant_id") or node.get("merchant_id")
    store_id = str(raw_store).strip() if raw_store is not None else None

    listing = ProductListing(
        platform=Platform.BLINKIT,
        product_id=product_id,
        title=title,
        brand=brand,
        variant_text=variant_text,
        mrp=mrp,
        selling_price=selling_price,
        in_stock=in_stock,
        delivery_eta_mins=_extract_eta_mins(node),
        deep_link=_build_web_url(title, product_id),
        image_url=image_url,
        store_id=store_id,
    )
    return normalize_listing(listing)


def parse_blinkit_search_payload(
    payload: Any,
    *,
    limit: int = 20,
) -> list[ProductListing]:
    """Parse Blinkit `/v1/layout/search` JSON into normalized ProductListings."""
    if not isinstance(payload, dict):
        raise HttpClientError("Blinkit search response was not a JSON object.")
    if payload.get("is_success") is False:
        msg = payload.get("message") or payload.get("error") or "is_success=False"
        raise HttpClientError(f"Blinkit search rejected request: {msg}")

    response = payload.get("response")
    snippets = response.get("snippets") if isinstance(response, dict) else None
    if not isinstance(snippets, list):
        return []

    listings: list[ProductListing] = []
    seen_ids: set[str] = set()

    def _walk(obj: Any) -> None:
        if len(listings) >= limit:
            return
        if isinstance(obj, dict):
            if _is_product_card(obj):
                parsed = _parse_product_card(obj)
                if parsed is not None and parsed.product_id not in seen_ids:
                    seen_ids.add(parsed.product_id)
                    listings.append(parsed)
                return
            for val in obj.values():
                _walk(val)
        elif isinstance(obj, list):
            for item in obj:
                _walk(item)

    _walk(snippets)
    return listings


class BlinkitAdapter(BaseAdapter):
    platform = Platform.BLINKIT

    def __init__(
        self,
        http_client: QuickCheckHttpClient,
        *,
        mode: Literal["mock", "live"] = "mock",
    ) -> None:
        super().__init__(http_client)
        self.mode = mode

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

    async def _fetch_live(
        self,
        query: str,
        location: LocationContext,
        *,
        limit: int,
    ) -> list[ProductListing]:
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json",
            "Origin": "https://blinkit.com",
            "Referer": f"https://blinkit.com/s/?q={quote_plus(query)}",
            "app_client": "consumer_web",
            "lat": str(location.lat),
            "lon": str(location.lon),
        }
        payload = await self.http_client.post_json(
            _BLINKIT_SEARCH_URL,
            params={"q": query, "search_type": "type_to_search"},
            headers=headers,
            json_body={},
        )
        return parse_blinkit_search_payload(payload, limit=limit)