from typing import Literal

from app.adapters._fixtures import search_mock_catalog
from app.adapters.base import BaseAdapter
from app.core.http_client import QuickCheckHttpClient
from app.schemas.product import LocationContext, Platform, ProductListing


class InstamartAdapter(BaseAdapter):
    platform = Platform.INSTAMART

    def __init__(
        self,
        http_client: QuickCheckHttpClient,
        *,
        mode: Literal["mock", "live"] = "mock",
    ) -> None:
        super().__init__(http_client)
        self.mode = mode

    async def search(
        self,
        query: str,
        location: LocationContext,
        *,
        limit: int = 20,
    ) -> list[ProductListing]:
        if self.mode == "mock":
            return search_mock_catalog(self.platform, query, limit=limit)
        return await self._fetch_live(query, location, limit=limit)

    async def _fetch_live(
        self,
        query: str,
        location: LocationContext,
        *,
        limit: int,
    ) -> list[ProductListing]:
        raise NotImplementedError(
            "Live Instamart adapter is not wired yet. Capture & verify the live JSON contract first."
        )