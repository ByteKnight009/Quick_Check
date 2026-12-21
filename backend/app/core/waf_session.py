import asyncio
import logging
import sys
import time
from dataclasses import dataclass
from typing import Any

from app.core.http_client import HttpClientError

logger = logging.getLogger(__name__)

DEFAULT_DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"
)


@dataclass(frozen=True, slots=True)
class WafSession:
    domain_key: str
    cookies: dict[str, str]
    cookie_header: str
    user_agent: str
    expires_at: float

    def is_expired(self) -> bool:
        return time.monotonic() >= self.expires_at


class WafSessionManager:
    """Mints and caches AWS WAF session cookies via headless browser on demand."""

    def __init__(
        self,
        *,
        ttl_seconds: int = 1200,
        user_agent: str = DEFAULT_DESKTOP_UA,
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self.user_agent = user_agent
        self._sessions: dict[str, WafSession] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def _get_lock(self, key: str) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        return lock

    def invalidate(self, domain_key: str) -> None:
        self._sessions.pop(domain_key, None)

    async def get_session(
        self,
        domain_key: str,
        *,
        bootstrap_url: str,
        domain_substring: str,
        extra_cookies: list[dict[str, Any]] | None = None,
        lat: float = 12.9716,
        lon: float = 77.5946,
        wait_cookie_name: str = "aws-waf-token",
        force_refresh: bool = False,
    ) -> WafSession:
        existing = self._sessions.get(domain_key)
        if not force_refresh and existing is not None and not existing.is_expired():
            return existing

        async with self._get_lock(domain_key):
            existing = self._sessions.get(domain_key)
            if not force_refresh and existing is not None and not existing.is_expired():
                return existing

            session = await self._mint_session(
                domain_key=domain_key,
                bootstrap_url=bootstrap_url,
                domain_substring=domain_substring,
                extra_cookies=extra_cookies,
                lat=lat,
                lon=lon,
                wait_cookie_name=wait_cookie_name,
            )
            self._sessions[domain_key] = session
            return session

    async def _mint_session(
        self,
        *,
        domain_key: str,
        bootstrap_url: str,
        domain_substring: str,
        extra_cookies: list[dict[str, Any]] | None,
        lat: float,
        lon: float,
        wait_cookie_name: str,
    ) -> WafSession:
        kwargs = {
            "domain_key": domain_key,
            "bootstrap_url": bootstrap_url,
            "domain_substring": domain_substring,
            "extra_cookies": extra_cookies,
            "lat": lat,
            "lon": lon,
            "wait_cookie_name": wait_cookie_name,
        }
        # On Windows, uvicorn --reload uses SelectorEventLoop which lacks subprocess
        # support required by Playwright; isolate Playwright on a ProactorEventLoop thread.
        if sys.platform == "win32":
            return await asyncio.to_thread(self._mint_session_win32_thread, **kwargs)
        return await self._mint_session_async(**kwargs)

    def _mint_session_win32_thread(self, **kwargs: Any) -> WafSession:
        with asyncio.Runner(loop_factory=asyncio.ProactorEventLoop) as runner:  # type: ignore[attr-defined]
            return runner.run(self._mint_session_async(**kwargs))

    async def _mint_session_async(
        self,
        *,
        domain_key: str,
        bootstrap_url: str,
        domain_substring: str,
        extra_cookies: list[dict[str, Any]] | None,
        lat: float,
        lon: float,
        wait_cookie_name: str,
    ) -> WafSession:
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise HttpClientError(
                f"Playwright is required to mint WAF cookies for {domain_key}. "
                "Install it with: uv add playwright"
            ) from exc

        logger.info("Minting fresh WAF session for %s via %s", domain_key, bootstrap_url)
        async with async_playwright() as p:
            browser = None
            launch_err: Exception | None = None
            for channel in ("msedge", "chrome", None):
                try:
                    kwargs: dict[str, Any] = {
                        "headless": True,
                        "args": [
                        "--disable-blink-features=AutomationControlled",
                        *(
                            ["--no-sandbox", "--disable-dev-shm-usage"]
                            if sys.platform.startswith("linux")
                            else []
                        ),
                    ],
                    }
                    if channel is not None:
                        kwargs["channel"] = channel
                    browser = await p.chromium.launch(**kwargs)
                    break
                except Exception as exc:  # noqa: BLE001 - try next installed browser channel
                    launch_err = exc

            if browser is None:
                raise HttpClientError(
                    f"Could not launch headless browser for {domain_key} WAF challenge: {launch_err}"
                )

            try:
                context = await browser.new_context(
                    user_agent=self.user_agent,
                    viewport={"width": 1280, "height": 800},
                    geolocation={"latitude": lat, "longitude": lon},
                    permissions=["geolocation"],
                    locale="en-IN",
                    timezone_id="Asia/Kolkata",
                )
                if extra_cookies:
                    await context.add_cookies(extra_cookies)

                page = await context.new_page()
                await page.goto(bootstrap_url, wait_until="domcontentloaded", timeout=30000)

                target = wait_cookie_name.lower()
                deadline = asyncio.get_running_loop().time() + 12.0
                cookies = await context.cookies()
                while asyncio.get_running_loop().time() < deadline:
                    if any(c["name"].lower() == target for c in cookies):
                        break
                    await asyncio.sleep(0.4)
                    cookies = await context.cookies()

                # Allow post-WAF bootstrap scripts to set session/device cookies
                await page.wait_for_timeout(1500)
                cookies = await context.cookies()
                await context.close()
            finally:
                await browser.close()

        filtered = {
            c["name"]: c["value"]
            for c in cookies
            if domain_substring.lower() in c.get("domain", "").lower()
        }
        if not filtered:
            filtered = {c["name"]: c["value"] for c in cookies}

        cookie_header = "; ".join(f"{k}={v}" for k, v in filtered.items())
        return WafSession(
            domain_key=domain_key,
            cookies=filtered,
            cookie_header=cookie_header,
            user_agent=self.user_agent,
            expires_at=time.monotonic() + self.ttl_seconds,
        )