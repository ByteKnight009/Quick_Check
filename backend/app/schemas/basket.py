from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.product import CompareResponse, LocationContext

BasketMode = Literal["pack", "unit"]
CheckoutStrategy = Literal["single", "split"]


class PlatformFeeBreakdown(BaseModel):
    handling_fee: float = 0.0
    delivery_fee: float = 0.0
    small_cart_fee: float = 0.0
    total_fees: float = 0.0
    free_delivery_threshold: float = 199.0
    amount_for_free_delivery: float = 0.0


class BasketRequest(BaseModel):
    items: list[str] = Field(min_length=1, max_length=20)
    mode: BasketMode = "pack"
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    pincode: str | None = Field(default=None, pattern=r"^\d{6}$")
    use_cache: bool = True
    include_fees: bool = True
    free_delivery_platforms: list[str] = Field(default_factory=list)
    prefetched_comparisons: dict[str, CompareResponse] = Field(default_factory=dict)


class BasketOption(BaseModel):
    platform: str
    title: str
    variant_text: str | None = None
    selling_price: float
    mrp: float | None = None
    price_per_base_unit: float | None = None
    price_unit_label: str | None = None
    deep_link: str | None = None
    image_url: str | None = None


class BasketItemResult(BaseModel):
    query: str
    found: bool
    matched_title: str | None = None
    best_option: BasketOption | None = None
    platform_options: dict[str, BasketOption] = Field(default_factory=dict)


class SplitPlatformCart(BaseModel):
    item_count: int
    items: list[str] = Field(default_factory=list)
    subtotal: float
    fees: PlatformFeeBreakdown = Field(default_factory=PlatformFeeBreakdown)
    estimated_total: float


class SinglePlatformBasket(BaseModel):
    subtotal: float
    fees: PlatformFeeBreakdown = Field(default_factory=PlatformFeeBreakdown)
    estimated_total: float = 0.0
    missing_items: list[str] = Field(default_factory=list)
    complete_basket: bool


class BasketResponse(BaseModel):
    location: LocationContext
    adapter_mode: Literal["mock", "live"]
    mode: BasketMode = "pack"
    include_fees: bool = True
    item_count: int
    split_order_total: float
    split_order_fees: float = 0.0
    split_order_grand_total: float = 0.0
    split_platform_carts: dict[str, SplitPlatformCart] = Field(default_factory=dict)
    best_single_platform: str | None = None
    best_single_total: float | None = None
    best_single_grand_total: float | None = None
    split_savings: float | None = None
    net_split_savings: float | None = None
    recommended_strategy: CheckoutStrategy | None = None
    items: list[BasketItemResult]
    single_platform_totals: dict[str, SinglePlatformBasket]
    total_latency_ms: int = 0