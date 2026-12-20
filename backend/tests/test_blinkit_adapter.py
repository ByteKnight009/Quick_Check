import pytest

from app.adapters.blinkit import parse_blinkit_search_payload
from app.core.http_client import HttpClientError
from app.schemas.product import Platform, QuantityUnit


def test_parse_blinkit_standard_and_nested_cards_and_dedup():
    payload = {
        "is_success": True,
        "response": {
            "snippets": [
                {
                    "widget_type": "image_text_vr_type_header",
                    "data": {"title": {"text": 'Showing results for "amul milk"'}},
                },
                {
                    "widget_type": "product_card_snippet_type_2",
                    "data": {
                        "identity": {"id": "1498728"},
                        "name": {"text": "Country Delight 25g Low Fat High Protein Cow Milk"},
                        "variant": {"text": "450 ml"},
                        "mrp": {"text": "₹54"},
                        "normal_price": {"text": "₹49"},
                        "inventory": 2,
                        "is_sold_out": False,
                        "eta_tag": {"title": {"text": "earliest"}},
                        "image": {"url": "https://cdn.grofers.com/sample-1.png"},
                        "atc_action": {
                            "add_to_cart": {
                                "cart_item": {
                                    "product_id": 1498728,
                                    "merchant_id": 33966,
                                    "price": 49,
                                    "mrp": 54,
                                    "unit": "450 ml",
                                    "inventory": 2,
                                    "brand": "Country Delight",
                                    "image_url": "https://cdn.grofers.com/sample-1.png",
                                }
                            }
                        },
                    },
                },
                {
                    "widget_type": "grid_container_vr",
                    "data": {
                        "items": [
                            {
                                "data": {
                                    "identity": {"id": "1498728"},
                                    "name": {"text": "Duplicate Card"},
                                    "normal_price": {"text": "₹49"},
                                }
                            },
                            {
                                "data": {
                                    "identity": {"id": "19512"},
                                    "name": {"text": "Amul Taaza Toned Milk"},
                                    "brand_name": {"text": "Amul"},
                                    "variant": {"text": "500 ml"},
                                    "mrp": {"text": "₹30"},
                                    "normal_price": {"text": "₹29"},
                                    "is_sold_out": True,
                                    "inventory": 0,
                                    "eta_tag": {"title": {"text": "11 MINS"}},
                                }
                            },
                        ]
                    },
                },
            ]
        },
    }

    items = parse_blinkit_search_payload(payload, limit=10)
    assert len(items) == 2

    first, second = items
    assert first.platform == Platform.BLINKIT
    assert first.product_id == "1498728"
    assert first.brand == "Country Delight"
    assert first.selling_price == 49.0
    assert first.mrp == 54.0
    assert first.quantity_value == 450.0
    assert first.quantity_unit == QuantityUnit.ML
    assert first.price_per_base_unit == 10.89
    assert first.in_stock is True
    assert first.delivery_eta_mins is None
    assert first.store_id == "33966"
    assert first.deep_link == (
        "https://blinkit.com/prn/country-delight-25g-low-fat-high-protein-cow-milk/prid/1498728"
    )

    assert second.product_id == "19512"
    assert second.brand == "Amul"
    assert second.selling_price == 29.0
    assert second.mrp == 30.0
    assert second.in_stock is False
    assert second.delivery_eta_mins == 11
    assert second.quantity_value == 500.0
    assert second.quantity_unit == QuantityUnit.ML


def test_parse_blinkit_raises_on_unsuccessful_payload():
    with pytest.raises(HttpClientError, match="rejected"):
        parse_blinkit_search_payload({"is_success": False, "message": "invalid coords"})