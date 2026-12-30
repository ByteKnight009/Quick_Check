import re

from app.core.cache import normalize_query
from app.schemas.product import Platform, ProductListing
from app.services.normalizer import normalize_listing

_MOCK_CATALOG: dict[Platform, list[dict[str, object]]] = {
    Platform.BLINKIT: [
        {
            "product_id": "mock-bk-amul-taaza-500",
            "title": "Taaza Toned Milk 500 ml",
            "brand": "Amul",
            "variant_text": "500 ml",
            "mrp": 30.0,
            "selling_price": 29.0,
            "in_stock": True,
            "delivery_eta_mins": 10,
        },
        {
            "product_id": "mock-bk-amul-salted-100",
            "title": "Amul Salted Butter",
            "brand": "Amul",
            "variant_text": "100 g",
            "mrp": 62.0,
            "selling_price": 60.0,
            "in_stock": True,
            "delivery_eta_mins": 10,
        },
        {
            "product_id": "mock-bk-maggi-280",
            "title": "Maggi Masala Noodles",
            "brand": "Maggi",
            "variant_text": "Pack of 4, 280 g",
            "mrp": 60.0,
            "selling_price": 56.0,
            "in_stock": True,
            "delivery_eta_mins": 10,
        },
        {
            "product_id": "mock-bk-tata-salt-1k",
            "title": "Tata Salt Iodised",
            "brand": "Tata",
            "variant_text": "1 kg",
            "mrp": 30.0,
            "selling_price": 26.0,
            "in_stock": False,
            "delivery_eta_mins": 10,
        },
        {
            "product_id": "mock-bk-atta-5k",
            "title": "Aashirvaad Shudh Chakki Atta",
            "brand": "Aashirvaad",
            "variant_text": "5 kg",
            "mrp": 260.0,
            "selling_price": 235.0,
            "in_stock": True,
            "delivery_eta_mins": 12,
        },
    ],
    Platform.ZEPTO: [
        {
            "product_id": "mock-zp-amul-taaza-1l",
            "title": "Amul Taaza Toned Fresh Milk 1 L",
            "brand": None,
            "variant_text": "1 L",
            "mrp": 58.0,
            "selling_price": 54.0,
            "in_stock": True,
            "delivery_eta_mins": 12,
        },
        {
            "product_id": "mock-zp-amul-salted-100",
            "title": "Amul Salted Butter",
            "brand": "Amul",
            "variant_text": "100 g",
            "mrp": 62.0,
            "selling_price": 58.0,
            "in_stock": True,
            "delivery_eta_mins": 12,
        },
        {
            "product_id": "mock-zp-maggi-280",
            "title": "Maggi Masala Noodles",
            "brand": "Maggi",
            "variant_text": "280 g",
            "mrp": 60.0,
            "selling_price": 58.0,
            "in_stock": True,
            "delivery_eta_mins": 12,
        },
        {
            "product_id": "mock-zp-tata-salt-1k",
            "title": "Tata Salt Iodised",
            "brand": "Tata",
            "variant_text": "1 kg",
            "mrp": 30.0,
            "selling_price": 28.0,
            "in_stock": True,
            "delivery_eta_mins": 12,
        },
        {
            "product_id": "mock-zp-atta-10k",
            "title": "Aashirvaad Shudh Chakki Atta",
            "brand": "Aashirvaad",
            "variant_text": "10 kg",
            "mrp": 500.0,
            "selling_price": 445.0,
            "in_stock": True,
            "delivery_eta_mins": 15,
        },
    ],
    Platform.INSTAMART: [
        {
            "product_id": "mock-im-amul-taaza-500",
            "title": "Amul Taaza Toned Milk",
            "brand": "Amul",
            "variant_text": "500 ml",
            "mrp": 30.0,
            "selling_price": 28.0,
            "in_stock": True,
            "delivery_eta_mins": 14,
        },
        {
            "product_id": "mock-im-amul-unsalted-100",
            "title": "Amul Unsalted Butter",
            "brand": "Amul",
            "variant_text": "100 g",
            "mrp": 65.0,
            "selling_price": 62.0,
            "in_stock": True,
            "delivery_eta_mins": 14,
        },
        {
            "product_id": "mock-im-maggi-560",
            "title": "Masala Maggi Noodles",
            "brand": "Maggi",
            "variant_text": "560 g",
            "mrp": 118.0,
            "selling_price": 108.0,
            "in_stock": True,
            "delivery_eta_mins": 14,
        },
        {
            "product_id": "mock-im-tata-salt-1k",
            "title": "Tata Iodised Salt",
            "brand": "Tata",
            "variant_text": "1 kg",
            "mrp": 30.0,
            "selling_price": 29.0,
            "in_stock": True,
            "delivery_eta_mins": 14,
        },
        {
            "product_id": "mock-im-atta-5k",
            "title": "Aashirvaad Shudh Chakki Atta",
            "brand": "Aashirvaad",
            "variant_text": "5 kg",
            "mrp": 260.0,
            "selling_price": 229.0,
            "in_stock": True,
            "delivery_eta_mins": 16,
        },
    ],
    Platform.BIGBASKET: [
        {
            "product_id": "mock-bb-amul-taaza-1l",
            "title": "Taaza Homogenised Toned Milk",
            "brand": "Amul",
            "variant_text": "1 L - Tetra Pak",
            "mrp": 74.0,
            "selling_price": 70.0,
            "in_stock": True,
            "delivery_eta_mins": 10,
        },
        {
            "product_id": "mock-bb-amul-salted-100",
            "title": "Amul Salted Butter",
            "brand": "Amul",
            "variant_text": "100 g",
            "mrp": 62.0,
            "selling_price": 59.0,
            "in_stock": True,
            "delivery_eta_mins": 10,
        },
        {
            "product_id": "mock-bb-maggi-280",
            "title": "Maggi 2-Minute Masala Noodles",
            "brand": "Maggi",
            "variant_text": "280 g (Pack of 4)",
            "mrp": 60.0,
            "selling_price": 55.0,
            "in_stock": True,
            "delivery_eta_mins": 10,
        },
        {
            "product_id": "mock-bb-tata-salt-1k",
            "title": "Tata Salt Vacuum Evaporated Iodised",
            "brand": "Tata",
            "variant_text": "1 kg",
            "mrp": 30.0,
            "selling_price": 27.0,
            "in_stock": True,
            "delivery_eta_mins": 10,
        },
        {
            "product_id": "mock-bb-atta-5k",
            "title": "Aashirvaad Shudh Chakki Atta",
            "brand": "Aashirvaad",
            "variant_text": "5 kg",
            "mrp": 260.0,
            "selling_price": 232.0,
            "in_stock": True,
            "delivery_eta_mins": 12,
        },
    ],
    Platform.FLIPKART_MINUTES: [
        {
            "product_id": "mock-fk-amul-taaza-500",
            "title": "Amul Taaza Toned Milk",
            "brand": "Amul",
            "variant_text": "500 ml",
            "mrp": 30.0,
            "selling_price": 28.0,
            "in_stock": True,
            "delivery_eta_mins": 12,
        },
        {
            "product_id": "mock-fk-amul-salted-100",
            "title": "Amul Pasteurised Salted Butter",
            "brand": "Amul",
            "variant_text": "100 g",
            "mrp": 62.0,
            "selling_price": 58.0,
            "in_stock": True,
            "delivery_eta_mins": 12,
        },
        {
            "product_id": "mock-fk-maggi-280",
            "title": "Maggi Masala Instant Noodles",
            "brand": "Maggi",
            "variant_text": "280 g",
            "mrp": 60.0,
            "selling_price": 54.0,
            "in_stock": True,
            "delivery_eta_mins": 12,
        },
        {
            "product_id": "mock-fk-tata-salt-1k",
            "title": "Tata Salt Iodised",
            "brand": "Tata",
            "variant_text": "1 kg",
            "mrp": 30.0,
            "selling_price": 25.0,
            "in_stock": True,
            "delivery_eta_mins": 12,
        },
        {
            "product_id": "mock-fk-atta-5k",
            "title": "Aashirvaad Shudh Chakki Atta",
            "brand": "Aashirvaad",
            "variant_text": "5 kg",
            "mrp": 260.0,
            "selling_price": 228.0,
            "in_stock": True,
            "delivery_eta_mins": 14,
        },
    ],
}


def search_mock_catalog(platform: Platform, query: str, limit: int = 20) -> list[ProductListing]:
    tokens = re.findall(r"[a-z0-9]+", normalize_query(query))
    if not tokens:
        return []

    matches: list[ProductListing] = []
    for entry in _MOCK_CATALOG.get(platform, ()):
        haystack = " ".join(
            str(entry.get(k) or "") for k in ("brand", "title", "variant_text")
        ).lower()
        words = set(re.findall(r"[a-z0-9]+", haystack))
        if all(tok in words for tok in tokens):
            listing = ProductListing(platform=platform, **entry)  # type: ignore[arg-type]
            matches.append(normalize_listing(listing))
            if len(matches) >= limit:
                break
    return matches