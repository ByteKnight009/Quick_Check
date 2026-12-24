from typing import Literal

from app.adapters.base import BaseAdapter
from app.adapters.blinkit import BlinkitAdapter
from app.adapters.instamart import InstamartAdapter
from app.adapters.zepto import ZeptoAdapter
from app.core.http_client import QuickCheckHttpClient
from app.core.waf_session import WafSessionManager
from app.schemas.product import Platform

__all__ = [
    "BaseAdapter",
    "BlinkitAdapter",
    "InstamartAdapter",
    "ZeptoAdapter",
    "build_adapters",
]


def build_adapters(
    http_client: QuickCheckHttpClient,
    *,
    mode: Literal["mock", "live"] = "mock",
    waf_manager: WafSessionManager | None = None,
) -> dict[Platform, BaseAdapter]:
    shared_waf = waf_manager or WafSessionManager()
    return {
        Platform.BLINKIT: BlinkitAdapter(http_client, mode=mode),
        Platform.ZEPTO: ZeptoAdapter(http_client, mode=mode, waf_manager=shared_waf),
        Platform.INSTAMART: InstamartAdapter(http_client, mode=mode, waf_manager=shared_waf),
    }