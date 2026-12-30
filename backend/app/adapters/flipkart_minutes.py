import re
from typing import Any, Literal
from urllib.parse import quote_plus

from app.adapters._fixtures import search_mock_catalog
from app.adapters.base import BaseAdapter
from app.core.http_client import QuickCheckHttpClient
from app.schemas.product import LocationContext, Platform, ProductListing
from app.services.normalizer import normalize_listing

_FK_PAGE_FETCH_URL = "https://1.rome.api.flipkart.com/api/4/page/fetch"
_FK_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 "
    "FKUA/website/42/website/Desktop"
)
_PRICE_RE = re.compile(r"(\d+(?:,\d+)*(?:\.\d+)?)")
_ETA_MIN_RE = re.compile(r"(\d+)\s*min", re.IGNORECASE)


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


def _clean_fk_image(url: str | None) -> str | None:
    if not url or not isinstance(url, str):
        return None
    cleaned = (
        url.strip()
        .replace("{@width}", "400")
        .replace("{@height}", "400")
        .replace("{@quality}", "70")
    )
    if cleaned.startswith("http://"):
        cleaned = "https://" + cleaned[len("http://") :]
    return cleaned or None


def _collect_fk_candidates(node: Any, out: list[dict[str, Any]], depth: int = 0) -> None:
    if depth > 18 or node is None:
        return
    if isinstance(node, list):
        for elem in node:
            _collect_fk_candidates(elem, out, depth + 1)
        return
    if not isinstance(node, dict):
        return

    # Product objects inside Flipkart page/fetch widgets
    has_pricing = isinstance(node.get("pricing"), dict)
    has_titles = isinstance(node.get("titles"), dict) or isinstance(node.get("title"), str)
    has_id = any(node.get(k) for k in ("id", "itemId", "listingId", "productId"))
    if has_pricing and has_titles and has_id:
        out.append(node)
        return

    for val in node.values():
        if isinstance(val, (dict, list)):
            _collect_fk_candidates(val, out, depth + 1)


def _extract_fk_prices(pricing: dict[str, Any]) -> tuple[float | None, float | None]:
    sp: float | None = None
    mrp: float | None = None

    final_price = pricing.get("finalPrice")
    if isinstance(final_price, dict):
        sp = _to_float(final_price.get("decimalValue") or final_price.get("value"))
    else:
        sp = _to_float(final_price)

    mrp_obj = pricing.get("mrp")
    if isinstance(mrp_obj, dict):
        mrp = _to_float(mrp_obj.get("decimalValue") or mrp_obj.get("value"))
    else:
        mrp = _to_float(mrp_obj)

    prices_list = pricing.get("prices")
    if isinstance(prices_list, list):
        for entry in prices_list:
            if not isinstance(entry, dict):
                continue
            ptype = str(entry.get("priceType") or "").upper()
            val = _to_float(entry.get("decimalValue") or entry.get("value"))
            if val is None:
                continue
            if ptype in ("FSP", "SELLING_PRICE", "SPECIAL_PRICE") and sp is None:
                sp = val
            elif ptype == "MRP" and mrp is None:
                mrp = val

    if sp is None and mrp is not None:
        sp = mrp
    return sp, mrp


def _extract_fk_in_stock(item: dict[str, Any]) -> bool:
    avail = item.get("availability")
    if isinstance(avail, dict):
        state = str(avail.get("displayState") or "").upper()
        if state in ("OUT_OF_STOCK", "CURRENTLY_UNAVAILABLE", "COMING_SOON", "SOLD_OUT"):
            return False
        if state == "IN_STOCK":
            return True
        if str(avail.get("intent") or "").lower() == "negative":
            return False
    if isinstance(item.get("inStock"), bool):
        return bool(item["inStock"])
    return True


def _extract_fk_image(item: dict[str, Any]) -> str | None:
    media = item.get("media")
    if isinstance(media, dict):
        images = media.get("images")
        if isinstance(images, list):
            for img in images:
                if isinstance(img, dict) and img.get("url"):
                    return _clean_fk_image(str(img["url"]))
                if isinstance(img, str):
                    return _clean_fk_image(img)
    for key in ("imageUrl", "image_url", "thumbnail"):
        if isinstance(item.get(key), str):
            return _clean_fk_image(item[key])
    return None


def _extract_fk_eta(item: dict[str, Any]) -> int | None:
    for key in ("eta", "deliveryEta", "slaText", "deliveryMessage"):
        val = item.get(key)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            return val
        if isinstance(val, str):
            m = _ETA_MIN_RE.search(val)
            if m:
                return int(m.group(1))
    return None


def parse_flipkart_minutes_payload(
    payload: Any,
    *,
    limit: int = 20,
    store_id: str | None = None,
) -> list[ProductListing]:
    """Parse Flipkart Minutes hyperlocal page/fetch JSON into normalized listings."""
    candidates: list[dict[str, Any]] = []
    _collect_fk_candidates(payload, candidates)

    listings: list[ProductListing] = []
    seen_ids: set[str] = set()

    for item in candidates:
        pid = str(
            item.get("id")
            or item.get("itemId")
            or item.get("listingId")
            or item.get("productId")
            or ""
        ).strip()
        if not pid or pid in seen_ids:
            continue

        titles = item.get("titles") if isinstance(item.get("titles"), dict) else {}
        title = str(
            titles.get("title")
            or titles.get("newTitle")
            or item.get("title")
            or item.get("name")
            or ""
        ).strip()
        if not title:
            continue

        pricing = item.get("pricing")
        if not isinstance(pricing, dict):
            continue
        sp, mrp = _extract_fk_prices(pricing)
        if sp is None or sp < 0:
            continue

        brand_raw = item.get("productBrand") or titles.get("superTitle") or item.get("brand")
        brand = str(brand_raw).strip() if isinstance(brand_raw, str) and brand_raw.strip() else None

        variant_raw = (
            titles.get("subtitle")
            or item.get("quantity")
            or item.get("packSize")
            or item.get("variant")
        )
        variant_text = (
            str(variant_raw).strip()
            if isinstance(variant_raw, str) and variant_raw.strip()
            else None
        )

        raw_url = item.get("baseUrl")
        if not raw_url and isinstance(item.get("action"), dict):
            raw_url = item["action"].get("url")
        deep_link: str | None = None
        if isinstance(raw_url, str) and raw_url.strip():
            deep_link = (
                raw_url.strip()
                if raw_url.strip().startswith("http")
                else f"https://www.flipkart.com{raw_url.strip()}"
            )

        listing = ProductListing(
            platform=Platform.FLIPKART_MINUTES,
            product_id=pid,
            title=title,
            brand=brand,
            variant_text=variant_text,
            mrp=mrp if (mrp is not None and mrp >= sp) else None,
            selling_price=sp,
            in_stock=_extract_fk_in_stock(item),
            delivery_eta_mins=_extract_fk_eta(item),
            deep_link=deep_link,
            image_url=_extract_fk_image(item),
            store_id=store_id,
        )
        listings.append(normalize_listing(listing))
        seen_ids.add(pid)
        if len(listings) >= limit:
            break

    return listings


class FlipkartMinutesAdapter(BaseAdapter):
    platform = Platform.FLIPKART_MINUTES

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

        pincode = (location.pincode or "560001").strip()
        payload = await self.http_client.post_json(
            _FK_PAGE_FETCH_URL,
            json_body={
                "pageUri": f"/search?q={quote_plus(query)}&marketplace=HYPERLOCAL",
                "locationContext": {"pincode": pincode},
                "isReloadRequest": True,
            },
            headers={
                "Accept": "*/*",
                "Content-Type": "application/json",
                "Origin": "https://www.flipkart.com",
                "Referer": "https://www.flipkart.com/",
                "X-User-Agent": _FK_USER_AGENT,
            },
        )
        return parse_flipkart_minutes_payload(payload, limit=limit)