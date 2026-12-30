from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, computed_field


class Platform(StrEnum):
    BLINKIT = "blinkit"
    ZEPTO = "zepto"
    INSTAMART = "instamart"
    BIGBASKET = "bigbasket"
    FLIPKART_MINUTES = "flipkart_minutes"


class QuantityUnit(StrEnum):
    G = "g"
    ML = "ml"
    PCS = "pcs"
    UNKNOWN = "unknown"


class LocationContext(BaseModel):
    lat: float = Field(ge=-90.0, le=90.0)
    lon: float = Field(ge=-180.0, le=180.0)
    pincode: str | None = None

    def geo_bucket(self, decimals: int = 2) -> str:
        """Round coordinates (~1.1 km grid at 2 decimals) for shared dark-store cache keys."""
        return f"{round(self.lat, decimals):.{decimals}f},{round(self.lon, decimals):.{decimals}f}"


class ProductListing(BaseModel):
    """Normalized product listing returned by any quick-commerce adapter.

    Convention: `quantity_value` holds the TOTAL normalized base quantity across
    the pack (e.g., '2 x 500 ml' -> quantity_value=1000, quantity_unit='ml', pack_count=2).
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    platform: Platform
    product_id: str
    title: str = Field(min_length=1)
    brand: str | None = None
    variant_text: str | None = None

    mrp: float | None = Field(default=None, ge=0)
    selling_price: float = Field(ge=0)

    quantity_value: float | None = Field(default=None, gt=0)
    quantity_unit: QuantityUnit = QuantityUnit.UNKNOWN
    pack_count: int = Field(default=1, ge=1)

    in_stock: bool = True
    delivery_eta_mins: int | None = Field(default=None, ge=0)
    deep_link: str | None = None
    image_url: str | None = None
    store_id: str | None = None

    @computed_field
    @property
    def discount_pct(self) -> float | None:
        if self.mrp is None or self.mrp <= 0 or self.selling_price >= self.mrp:
            return None
        return round(((self.mrp - self.selling_price) / self.mrp) * 100, 1)

    @computed_field
    @property
    def price_unit_label(self) -> str | None:
        if self.quantity_value is None or self.quantity_unit == QuantityUnit.UNKNOWN:
            return None
        if self.quantity_unit == QuantityUnit.G:
            return "₹/100g"
        if self.quantity_unit == QuantityUnit.ML:
            return "₹/100ml"
        return "₹/pc"

    @computed_field
    @property
    def price_per_base_unit(self) -> float | None:
        """Unit price normalized to ₹/100g, ₹/100ml, or ₹/pc for fair cross-pack ranking."""
        if self.quantity_value is None or self.quantity_unit == QuantityUnit.UNKNOWN:
            return None
        multiplier = 100.0 if self.quantity_unit in (QuantityUnit.G, QuantityUnit.ML) else 1.0
        return round((self.selling_price / self.quantity_value) * multiplier, 2)


class PlatformResult(BaseModel):
    platform: Platform
    ok: bool = True
    items: list[ProductListing] = Field(default_factory=list)
    latency_ms: int = Field(default=0, ge=0)
    cached: bool = False
    error: str | None = None
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class MatchedProductGroup(BaseModel):
    group_id: str
    canonical_title: str
    brand: str | None = None
    quantity_unit: QuantityUnit = QuantityUnit.UNKNOWN
    best_price: float | None = None
    best_unit_price: float | None = None
    best_platform: Platform | None = None
    listings: list[ProductListing] = Field(default_factory=list)


class CompareResponse(BaseModel):
    query: str
    location: LocationContext
    total_listings: int = Field(default=0, ge=0)
    groups: list[MatchedProductGroup] = Field(default_factory=list)
    platform_statuses: list[PlatformResult] = Field(default_factory=list)
    total_latency_ms: int = Field(default=0, ge=0)