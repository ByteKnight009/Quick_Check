import json
import logging
import re
from typing import Any, Literal
from urllib.parse import quote_plus

from app.adapters._fixtures import search_mock_catalog
from app.adapters.base import BaseAdapter
from app.core.http_client import QuickCheckHttpClient
from app.schemas.product import LocationContext, Platform, ProductListing
from app.services.normalizer import normalize_listing

logger = logging.getLogger(__name__)

_BB_LISTING_URL = "https://www.bigbasket.com/listing-svc/v2/products"
_BB_HTML_URL = "https://www.bigbasket.com/ps/"
_PRICE_RE = re.compile(r"(\d+(?:,\d+)*(?:\.\d+)?)")
_ETA_MIN_RE = re.compile(r"(\d+)\s*min", re.IGNORECASE)
_NEXT_DATA_RE = re.compile(
    r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)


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


def _to_eta_mins(item: dict[str, Any]) -> int | None:
    for key in ("eta", "delivery_eta", "eta_str", "delivery_eta_mins"):
        val = item.get(key)
        if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
            return val
        if isinstance(val, str):
            m = _ETA_MIN_RE.search(val)
            if m:
                return int(m.group(1))
        if isinstance(val, dict):
            for sub in ("value", "min", "text", "label", "eta"):
                sub_val = val.get(sub)
                if isinstance(sub_val, int) and not isinstance(sub_val, bool):
                    return sub_val
                if isinstance(sub_val, str):
                    m = _ETA_MIN_RE.search(sub_val)
                    if m:
                        return int(m.group(1))
    return None


def _collect_bb_products(node: Any, out: list[dict[str, Any]], depth: int = 0) -> None:
    if depth > 14 or node is None:
        return
    if isinstance(node, list):
        for elem in node:
            _collect_bb_products(elem, out, depth + 1)
        return
    if not isinstance(node, dict):
        return

    products = node.get("products")
    if isinstance(products, list):
        for prod in products:
            if isinstance(prod, dict) and (prod.get("desc") or prod.get("p_desc") or prod.get("name")):
                out.append(prod)
                children = prod.get("children")
                if isinstance(children, list):
                    for child in children:
                        if isinstance(child, dict):
                            out.append(child)

    for key, val in node.items():
        if key in ("products", "children"):
            continue
        if isinstance(val, (dict, list)):
            _collect_bb_products(val, out, depth + 1)


def _extract_bb_prices(item: dict[str, Any]) -> tuple[float | None, float | None]:
    pricing = item.get("pricing")
    sp: float | None = None
    mrp: float | None = None

    if isinstance(pricing, dict):
        disc = pricing.get("discount")
        if isinstance(disc, dict):
            prim = disc.get("prim_price")
            if isinstance(prim, dict):
                sp = _to_float(prim.get("sp"))
            if sp is None:
                sp = _to_float(disc.get("sp"))
            mrp = _to_float(disc.get("mrp"))
        if sp is None:
            sp = _to_float(pricing.get("sp"))
        if mrp is None:
            mrp = _to_float(pricing.get("mrp"))

    if sp is None:
        sp = _to_float(item.get("sp") or item.get("selling_price") or item.get("price"))
    if mrp is None:
        mrp = _to_float(item.get("mrp"))

    if sp is None and mrp is not None:
        sp = mrp
    return sp, mrp


def _extract_bb_image(item: dict[str, Any]) -> str | None:
    images = item.get("images")
    if isinstance(images, list):
        for img in images:
            if isinstance(img, dict):
                for size_key in ("m", "l", "s", "ml", "xl", "url"):
                    url = img.get(size_key)
                    if isinstance(url, str) and url.strip():
                        return url.strip()
            elif isinstance(img, str) and img.strip():
                return img.strip()
    for key in ("p_img_url", "image_url", "img"):
        val = item.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _extract_bb_in_stock(item: dict[str, Any]) -> bool:
    avail = item.get("availability")
    if isinstance(avail, dict):
        status = str(avail.get("avail_status") or "").strip()
        if status:
            return status == "001"
        btn = str(avail.get("button") or "").strip().lower()
        if btn in ("notify me", "out of stock", "sold out"):
            return False
        if btn == "add":
            return True
    if isinstance(item.get("in_stock"), bool):
        return bool(item["in_stock"])
    return True


def parse_bigbasket_payload(
    payload: Any,
    *,
    limit: int = 20,
    store_id: str | None = None,
) -> list[ProductListing]:
    """Parse BigBasket listing-svc JSON or __NEXT_DATA__ SSR payload into normalized listings."""
    if isinstance(payload, str):
        m = _NEXT_DATA_RE.search(payload)
        if not m:
            return []
        try:
            payload = json.loads(m.group(1))
        except json.JSONDecodeError:
            return []

    raw_products: list[dict[str, Any]] = []
    _collect_bb_products(payload, raw_products)

    listings: list[ProductListing] = []
    seen_ids: set[str] = set()

    for item in raw_products:
        pid = str(item.get("id") or item.get("sku_id") or "").strip()
        title = str(item.get("desc") or item.get("p_desc") or item.get("name") or "").strip()
        if not pid or not title or pid in seen_ids:
            continue

        sp, mrp = _extract_bb_prices(item)
        if sp is None or sp < 0:
            continue

        brand_raw = item.get("brand")
        brand: str | None = None
        if isinstance(brand_raw, dict):
            bname = brand_raw.get("name")
            brand = str(bname).strip() if bname else None
        elif isinstance(brand_raw, str) and brand_raw.strip():
            brand = brand_raw.strip()

        variant_parts = [
            str(item.get(k)).strip()
            for k in ("w", "weight", "pack_desc")
            if isinstance(item.get(k), str) and str(item.get(k)).strip()
        ]
        variant_text = variant_parts[0] if variant_parts else None

        abs_url = item.get("absolute_url")
        deep_link: str | None = None
        if isinstance(abs_url, str) and abs_url.strip():
            deep_link = (
                abs_url.strip()
                if abs_url.strip().startswith("http")
                else f"https://www.bigbasket.com{abs_url.strip()}"
            )

        listing = ProductListing(
            platform=Platform.BIGBASKET,
            product_id=pid,
            title=title,
            brand=brand,
            variant_text=variant_text,
            mrp=mrp if (mrp is not None and mrp >= sp) else None,
            selling_price=sp,
            in_stock=_extract_bb_in_stock(item),
            delivery_eta_mins=_to_eta_mins(item),
            deep_link=deep_link,
            image_url=_extract_bb_image(item),
            store_id=store_id,
        )
        listings.append(normalize_listing(listing))
        seen_ids.add(pid)
        if len(listings) >= limit:
            break

    return listings


class BigBasketAdapter(BaseAdapter):
    platform = Platform.BIGBASKET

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

        headers = {
            "Accept": "application/json, text/plain, */*",
            "Origin": "https://www.bigbasket.com",
            "Referer": f"https://www.bigbasket.com/ps/?q={quote_plus(query)}",
            "X-Channel": "BB-WEB",
        }
        try:
            payload = await self.http_client.get_json(
                _BB_LISTING_URL,
                params={"type": "ps", "slug": query, "page": "1", "bucket_id": "0"},
                headers=headers,
            )
            items = parse_bigbasket_payload(payload, limit=limit)
            if items:
                return items
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            logger.debug(
                "BigBasket API attempt failed; falling back to HTML: %s",
                exc,
            )

        html = await self.http_client.get_text(
            _BB_HTML_URL,
            params={"q": query},
            headers={"Accept": "text/html,application/xhtml+xml"},
        )
        return parse_bigbasket_payload(html, limit=limit)