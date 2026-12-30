from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Always resolves to backend/.env even if started from repo root
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # App
    app_name: str = "QuickCheck Price Aggregator"
    app_env: str = "development"
    debug: bool = True
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    # Default location fallback
    default_lat: float = Field(default=12.9716, ge=-90.0, le=90.0)
    default_lon: float = Field(default=77.5946, ge=-180.0, le=180.0)
    default_pincode: str | None = "560001"

    # Cache
    redis_url: str | None = None
    cache_ttl_seconds: int = Field(default=600, ge=30, le=86400)
    geo_bucket_decimals: int = Field(default=2, ge=1, le=4)

    # HTTP / TLS impersonation / Proxy
    proxy_url: str | None = None
    impit_browser_profile: str = "firefox"
    request_timeout_seconds: float = Field(default=10.0, gt=0.5, le=60.0)
    max_retries: int = Field(default=2, ge=0, le=5)
    adapter_concurrency_limit: int = Field(default=5, ge=1, le=10)

    # Adapter mode: "mock" for local fixture dev, "live" once endpoints are wired
    adapter_mode: Literal["mock", "live"] = "mock"

    # Platforms active in Phase 1
    enabled_platforms: list[str] = Field(
        default_factory=lambda: ["blinkit", "zepto", "instamart", "bigbasket", "flipkart_minutes"]
    )

    # Optional static UI serving (used in Docker / single-container deployments)
    serve_frontend: bool = False
    frontend_dist_dir: str | None = None

    @field_validator("redis_url", "proxy_url", "default_pincode", "frontend_dist_dir", mode="before")
    @classmethod
    def _empty_str_to_none(cls, v: object) -> object:
        if isinstance(v, str) and not v.strip():
            return None
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()