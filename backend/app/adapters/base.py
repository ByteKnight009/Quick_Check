import logging
import time
from abc import ABC, abstractmethod

from app.core.http_client import HttpClientError, QuickCheckHttpClient
from app.schemas.product import (
    LocationContext,
    Platform,
    PlatformResult,
    ProductListing,
)

logger = logging.getLogger(__name__)


class BaseAdapter(ABC):
    """Shared contract for all quick-commerce platform adapters."""

    platform: Platform

    def __init__(self, http_client: QuickCheckHttpClient) -> None:
        self.http_client = http_client

    @abstractmethod
    async def search(
        self,
        query: str,
        location: LocationContext,
        *,
        limit: int = 20,
    ) -> list[ProductListing]:
        """Fetch and normalize product listings for `query` near `location`."""

    async def safe_search(
        self,
        query: str,
        location: LocationContext,
        *,
        limit: int = 20,
    ) -> PlatformResult:
        """Run `search()` with timing and error isolation so one failure never breaks the fan-out."""
        started = time.perf_counter()
        try:
            items = await self.search(query, location, limit=limit)
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            return PlatformResult(
                platform=self.platform,
                ok=True,
                items=items[:limit],
                latency_ms=elapsed_ms,
                cached=False,
            )
        except HttpClientError as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            logger.warning("[%s] upstream error: %s", self.platform, exc)
            return PlatformResult(
                platform=self.platform,
                ok=False,
                items=[],
                latency_ms=elapsed_ms,
                cached=False,
                error=f"{type(exc).__name__}: {exc}",
            )
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            logger.exception("[%s] unexpected adapter error", self.platform)
            return PlatformResult(
                platform=self.platform,
                ok=False,
                items=[],
                latency_ms=elapsed_ms,
                cached=False,
                error=f"{type(exc).__name__}: {exc}",
            )