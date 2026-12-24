import pytest

from app.adapters.instamart import parse_instamart_payload
from app.core.http_client import BotBlockedError, HttpClientError
from app.schemas.product import Platform, QuantityUnit


def test_parse_instamart_payload_money_stock_and_dedup() -> None:
    payload = {
        "statusCode": 0,
        "data": {
            "cards": [
                {
                    "card": {
                        "card": {
                            "gridElements": {
                                "infoWithStyle": {
                                    "items": [
                                        {
                                            "displayName": "Kurkure Masala Munch",
                                            "brand": "Kurkure",
                                            "inStock": True,
                                            "variations": [
                                                {
                                                    "skuId": "SKU_MULTI",
                                                    "spinId": "SPIN_MULTI",
                                                    "quantityDescription": "78.9 g x 3",
                                                    "displayName": "Kurkure Chilli Chatka",
                                                    "brandName": "Kurkure",
                                                    "listingVariant": False,
                                                    "imageIds": ["NI_CATALOG/img2.png"],
                                                    "price": {
                                                        "mrp": {"units": "60", "nanos": 0},
                                                        "offerPrice": {"units": "54", "nanos": 500000000},
                                                    },
                                                    "inventory": {"inStock": False},
                                                },
                                                {
                                                    "skuId": "SKU_1",
                                                    "spinId": "SPIN_1",
                                                    "quantityDescription": "80 g",
                                                    "displayName": "Kurkure Masala Munch",
                                                    "brandName": "Kurkure",
                                                    "listingVariant": True,
                                                    "imageIds": ["NI_CATALOG/img1.jpg"],
                                                    "price": {
                                                        "mrp": {"units": "20", "nanos": 0},
                                                        "offerPrice": {"units": "16", "nanos": 0},
                                                    },
                                                    "inventory": {"inStock": True},
                                                },
                                                {
                                                    "skuId": "SKU_1",
                                                    "quantityDescription": "80 g",
                                                    "displayName": "Kurkure Masala Munch",
                                                    "price": {"offerPrice": {"units": "16", "nanos": 0}},
                                                },
                                            ],
                                        }
                                    ]
                                }
                            }
                        }
                    }
                }
            ]
        },
    }

    items = parse_instamart_payload(payload, limit=10)
    assert len(items) == 2

    # listingVariant=True should come first
    first, second = items
    assert first.platform == Platform.INSTAMART
    assert first.product_id == "SKU_1"
    assert first.mrp == 20.0
    assert first.selling_price == 16.0
    assert first.quantity_value == 80.0
    assert first.quantity_unit == QuantityUnit.G
    assert first.in_stock is True
    assert first.image_url == (
        "https://instamart-media-assets.swiggy.com/swiggy/image/upload/fl_lossy,f_auto,q_auto,h_600/NI_CATALOG/img1.jpg"
    )
    assert first.deep_link == "https://www.swiggy.com/instamart/item/SPIN_1"

    assert second.product_id == "SKU_MULTI"
    assert second.selling_price == 54.5
    assert second.in_stock is False


def test_parse_instamart_raises_on_429_and_bad_payload() -> None:
    with pytest.raises(BotBlockedError):
        parse_instamart_payload({"statusCode": 429, "data": {}})

    with pytest.raises(HttpClientError):
        parse_instamart_payload(["not-a-dict"])