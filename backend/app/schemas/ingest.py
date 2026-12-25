from typing import Any

from pydantic import BaseModel, Field

from app.schemas.product import Platform


class RawPlatformPayload(BaseModel):
    platform: Platform
    payload: Any
    latency_ms: int = Field(default=0, ge=0)
    store_id: str | None = None


class IngestCompareRequest(BaseModel):
    query: str = Field(min_length=1, max_length=120)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    pincode: str | None = Field(default=None, pattern=r"^\d{6}$")
    limit_per_platform: int = Field(default=20, ge=1, le=50)
    payloads: list[RawPlatformPayload] = Field(min_length=1, max_length=3)