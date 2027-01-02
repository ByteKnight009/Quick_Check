from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.schemas.location import LocationSuggestion
from app.services.geocoder import (
    clear_geocoder_cache,
    reverse_geocode,
    search_locations,
)


@pytest.mark.asyncio
async def test_search_locations_nominatim_pincode_and_label() -> None:
    clear_geocoder_cache()

    async def fake_fetch(url: str, params: dict[str, Any]) -> Any:
        assert "nominatim" in url
        assert params.get("postalcode") == "221005"
        return [
            {
                "lat": "25.279712",
                "lon": "83.000745",
                "display_name": "Lanka, Varanasi, Uttar Pradesh, 221005, India",
                "address": {
                    "suburb": "Lanka",
                    "city": "Varanasi",
                    "state": "Uttar Pradesh",
                    "postcode": "221005",
                },
            }
        ]

    results = await search_locations("221005", limit=5, fetcher=fake_fetch, ola_api_key="")

    assert len(results) == 1
    assert results[0].label == "Lanka, Varanasi (221005)"
    assert results[0].pincode == "221005"
    assert results[0].lat == 25.2797
    assert results[0].lon == 83.0007


@pytest.mark.asyncio
async def test_search_locations_falls_back_to_photon_on_rate_limit() -> None:
    clear_geocoder_cache()

    async def fake_fetch(url: str, params: dict[str, Any]) -> Any:
        if "nominatim" in url:
            raise OSError("429 rate limited")
        return {
            "features": [
                {
                    "geometry": {"coordinates": [77.6408, 12.9784]},
                    "properties": {
                        "name": "Indiranagar",
                        "city": "Bengaluru",
                        "state": "Karnataka",
                        "postcode": "560038",
                        "countrycode": "IN",
                    },
                }
            ]
        }

    results = await search_locations("Indiranagar", limit=5, fetcher=fake_fetch, ola_api_key="")

    assert len(results) == 1
    assert results[0].label == "Indiranagar, Bengaluru (560038)"
    assert results[0].pincode == "560038"


@pytest.mark.asyncio
async def test_reverse_geocode_resolves_locality() -> None:
    clear_geocoder_cache()

    async def fake_fetch(url: str, params: dict[str, Any]) -> Any:
        assert "reverse" in url
        return {
            "lat": "25.6127",
            "lon": "85.1186",
            "display_name": "Boring Road, Patna, Bihar, 800001, India",
            "address": {
                "neighbourhood": "Boring Road",
                "city": "Patna",
                "state": "Bihar",
                "postcode": "800001",
            },
        }

    loc = await reverse_geocode(25.6127, 85.1186, fetcher=fake_fetch, ola_api_key="")

    assert loc is not None
    assert loc.id == "gps"
    assert loc.label == "Boring Road, Patna (800001)"
    assert loc.pincode == "800001"


def test_location_api_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    sample = LocationSuggestion(
        id="custom-18.5204-73.8567",
        label="Shivajinagar, Pune (411005)",
        full_address="Shivajinagar, Pune, Maharashtra, 411005, India",
        lat=18.5204,
        lon=73.8567,
        pincode="411005",
        city="Pune",
        state="Maharashtra",
    )

    async def fake_search(q: str, limit: int = 6):
        return [sample]

    async def fake_reverse(lat: float, lon: float):
        return None

    monkeypatch.setattr("app.api.routes.search_locations", fake_search)
    monkeypatch.setattr("app.api.routes.reverse_geocode", fake_reverse)

    settings = Settings(adapter_mode="mock", redis_url=None)
    with TestClient(create_app(settings), base_url="http://127.0.0.1:8000") as client:
        s_resp = client.get("/api/v1/locations/search", params={"q": "Pune"})
        assert s_resp.status_code == 200
        assert s_resp.json()["results"][0]["label"] == "Shivajinagar, Pune (411005)"

        r_resp = client.get("/api/v1/locations/reverse", params={"lat": 18.5204, "lon": 73.8567})
        assert r_resp.status_code == 200
        assert r_resp.json()["label"] == "My GPS (18.5204, 73.8567)"


@pytest.mark.asyncio
async def test_reverse_geocode_falls_back_to_photon() -> None:
    clear_geocoder_cache()

    async def fake_fetch(url: str, params: dict[str, Any]) -> Any:
        if "nominatim" in url:
            raise OSError("429 rate limited")
        assert "photon" in url and "reverse" in url
        return {
            "features": [
                {
                    "geometry": {"coordinates": [83.0007, 25.2797]},
                    "properties": {
                        "name": "Lanka",
                        "city": "Varanasi",
                        "state": "Uttar Pradesh",
                        "postcode": "221005",
                        "countrycode": "IN",
                    },
                }
            ]
        }

    loc = await reverse_geocode(25.2797, 83.0007, fetcher=fake_fetch, ola_api_key="")
    assert loc is not None
    assert loc.label == "Lanka, Varanasi (221005)"
    assert loc.pincode == "221005"


@pytest.mark.asyncio
async def test_ola_maps_autocomplete_and_reverse() -> None:
    clear_geocoder_cache()

    async def fake_fetch(url: str, params: dict[str, Any]) -> Any:
        assert params.get("api_key") == "test-ola-key"
        if "autocomplete" in url:
            return {
                "predictions": [
                    {
                        "description": "Kankarbagh Main Road, Patna, Bihar 800020, India",
                        "structured_formatting": {
                            "main_text": "Kankarbagh Main Road",
                            "secondary_text": "Patna, Bihar",
                        },
                        "geometry": {"location": {"lat": 25.6029, "lng": 85.1558}},
                    }
                ]
            }
        assert "reverse-geocode" in url
        return {
            "results": [
                {
                    "formatted_address": "Lanka, Varanasi, Uttar Pradesh 221005, India",
                    "name": "Lanka",
                    "geometry": {"location": {"lat": 25.2797, "lng": 83.0007}},
                    "address_components": [
                        {"long_name": "Lanka", "types": ["sublocality_level_1"]},
                        {"long_name": "Varanasi", "types": ["locality"]},
                        {"long_name": "Uttar Pradesh", "types": ["administrative_area_level_1"]},
                        {"long_name": "221005", "types": ["postal_code"]},
                    ],
                }
            ]
        }

    search_res = await search_locations(
        "Kankarbagh",
        limit=5,
        fetcher=fake_fetch,
        ola_api_key="test-ola-key",
    )
    assert len(search_res) == 1
    assert search_res[0].label == "Kankarbagh Main Road, Patna (800020)"
    assert search_res[0].pincode == "800020"

    rev_res = await reverse_geocode(
        25.2797,
        83.0007,
        fetcher=fake_fetch,
        ola_api_key="test-ola-key",
    )
    assert rev_res is not None
    assert rev_res.label == "Lanka, Varanasi (221005)"
    assert rev_res.pincode == "221005"


@pytest.mark.asyncio
async def test_ola_maps_full_secondary_text_and_component_priority() -> None:
    clear_geocoder_cache()

    async def fake_fetch(url: str, params: dict[str, Any]) -> Any:
        if "autocomplete" in url:
            return {
                "predictions": [
                    {
                        "description": (
                            "Kankarbagh Panch Shiv Mandir, Kankarbagh Rd, "
                            "Kankarbagh Colony, Khasmahal, Patrakar Nagar, "
                            "Patna, Bihar, 800020, India"
                        ),
                        "structured_formatting": {
                            "main_text": "Kankarbagh Panch Shiv Mandir",
                            "secondary_text": (
                                "Kankarbagh Rd, Kankarbagh Colony, Khasmahal, "
                                "Patrakar Nagar, Patna, Bihar, 800020, India"
                            ),
                        },
                        "geometry": {"location": {"lat": 25.5966, "lng": 85.148}},
                    }
                ]
            }
        return {
            "results": [
                {
                    "formatted_address": "Kankarbagh, Patna, Bihar, 800020, India",
                    "name": "Kankarbagh Rd",
                    "geometry": {"location": {"lat": 25.5937, "lng": 85.1546}},
                    "address_components": [
                        {"long_name": "Kankarbagh Rd", "types": ["route"]},
                        {"long_name": "Patna District", "types": ["administrative_area_level_2"]},
                        {"long_name": "Kankarbagh", "types": ["sublocality_level_1"]},
                        {"long_name": "Patna", "types": ["locality"]},
                        {"long_name": "Bihar", "types": ["administrative_area_level_1"]},
                        {"long_name": "800020", "types": ["postal_code"]},
                    ],
                }
            ]
        }

    search_res = await search_locations(
        "Kankarbagh",
        limit=5,
        fetcher=fake_fetch,
        ola_api_key="test-ola-key",
    )
    assert len(search_res) == 1
    assert search_res[0].city == "Patna"
    assert search_res[0].state == "Bihar"
    assert search_res[0].pincode == "800020"
    assert search_res[0].label == "Kankarbagh Panch Shiv Mandir, Patna (800020)"

    rev_res = await reverse_geocode(
        25.5937,
        85.1546,
        fetcher=fake_fetch,
        ola_api_key="test-ola-key",
    )
    assert rev_res is not None
    assert rev_res.city == "Patna"
    assert rev_res.state == "Bihar"
    assert rev_res.label == "Kankarbagh, Patna (800020)"
