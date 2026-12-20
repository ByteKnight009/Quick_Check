import pytest

from app.adapters.zepto import parse_zepto_search_payload
from app.core.http_client import HttpClientError
from app.schemas.product import Platform, QuantityUnit


def test_parse_zepto_payload_paise_conversion_stock_and_dedup():
    payload = {
        "pageProductCount": 2,
        "layout": [
            {"widgetId": "HEADER"},
            {
                "data": {
                    "resolver": {
                        "data": {
                            "items": [
                                {
                                    "productResponse": {
                                        "id": "obj-1",
                                        "storeId": "store-abc",
                                        "discountedSellingPrice": 3500,
                                        "sellingPrice": 3600,
                                        "mrp": 3600,
                                        "outOfStock": False,
                                        "isActive": True,
                                        "availableQuantity": 9,
                                        "product": {
                                            "name": "Amul Gold Full Cream Fresh Milk | Pouch",
                                            "brand": "Amul",
                                        },
                                        "productVariant": {
                                            "id": "pvid-1",
                                            "formattedPacksize": "500 ml",
                                            "mrp": 3600,
                                            "images": [
                                                {"path": "cms/product_variant/sample.png"}
                                            ],
                                        },
                                    }
                                },
                                {
                                    "productResponse": {
                                        "id": "obj-dup",
                                        "product": {"name": "Duplicate Variant"},
                                        "productVariant": {"id": "pvid-1"},
                                        "sellingPrice": 3500,
                                    }
                                },
                                {
                                    "productResponse": {
                                        "id": "obj-2",
                                        "storeId": "store-abc",
                                        "discountedSellingPrice": 0,
                                        "sellingPrice": 5400,
                                        "mrp": 5800,
                                        "outOfStock": True,
                                        "isActive": True,
                                        "availableQuantity": 0,
                                        "product": {
                                            "name": "Amul Taaza Toned Milk",
                                            "brand": "Amul",
                                        },
                                        "productVariant": {
                                            "id": "pvid-2",
                                            "packsize": 1,
                                            "unitOfMeasure": "LITRE",
                                        },
                                    }
                                },
                            ]
                        }
                    }
                }
            },
        ],
    }

    items = parse_zepto_search_payload(payload, limit=10)
    assert len(items) == 2

    first, second = items
    assert first.platform == Platform.ZEPTO
    assert first.product_id == "pvid-1"
    assert first.brand == "Amul"
    assert first.selling_price == 35.0
    assert first.mrp == 36.0
    assert first.quantity_value == 500.0
    assert first.quantity_unit == QuantityUnit.ML
    assert first.price_per_base_unit == 7.0
    assert first.in_stock is True
    assert first.image_url == "https://cdn.zeptonow.com/production/cms/product_variant/sample.png"
    assert first.deep_link == (
        "https://www.zepto.com/pn/amul-gold-full-cream-fresh-milk-pouch/pvid/pvid-1"
    )

    assert second.product_id == "pvid-2"
    assert second.variant_text == "1 L"
    assert second.selling_price == 54.0
    assert second.mrp == 58.0
    assert second.quantity_value == 1000.0
    assert second.quantity_unit == QuantityUnit.ML
    assert second.in_stock is False


def test_parse_zepto_rejects_non_dict():
    with pytest.raises(HttpClientError):
        parse_zepto_search_payload(["not-a-dict"])