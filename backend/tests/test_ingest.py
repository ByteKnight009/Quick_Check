from fastapi.testclient import TestClient

from app.main import app


def test_ingest_compare_parses_valid_and_isolates_invalid_payloads() -> None:
    instamart_raw = {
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
                                                    "skuId": "IM_SKU_1",
                                                    "spinId": "IM_SPIN_1",
                                                    "quantityDescription": "80 g",
                                                    "displayName": "Kurkure Masala Munch",
                                                    "brandName": "Kurkure",
                                                    "listingVariant": True,
                                                    "price": {
                                                        "mrp": {"units": "20", "nanos": 0},
                                                        "offerPrice": {"units": "16", "nanos": 0},
                                                    },
                                                    "inventory": {"inStock": True},
                                                }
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

    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/ingest/compare",
            json={
                "query": "kurkure",
                "lat": 12.9716,
                "lon": 77.5946,
                "pincode": "560001",
                "payloads": [
                    {"platform": "instamart", "payload": instamart_raw, "latency_ms": 145},
                    {"platform": "blinkit", "payload": {"is_success": False}, "latency_ms": 80},
                ],
            },
        )

    assert resp.status_code == 200
    data = resp.json()
    assert data["query"] == "kurkure"
    assert data["total_listings"] == 1
    assert len(data["groups"]) == 1
    assert data["groups"][0]["best_platform"] == "instamart"
    assert data["groups"][0]["best_price"] == 16.0

    statuses = {s["platform"]: s for s in data["platform_statuses"]}
    assert statuses["instamart"]["ok"] is True
    assert statuses["instamart"]["latency_ms"] == 145
    assert statuses["blinkit"]["ok"] is False
    assert statuses["blinkit"]["error"]


def test_ingest_compare_rejects_empty_payload_list() -> None:
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/ingest/compare",
            json={"query": "milk", "payloads": []},
        )
    assert resp.status_code == 422