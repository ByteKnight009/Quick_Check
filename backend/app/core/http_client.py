import asyncio
import json
import logging
import random
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from impit import AsyncClient

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)


class HttpClientError(Exception):
    """Base error raised by QuickCheckHttpClient."""


class UpstreamHttpError(HttpClientError):
    """Raised when an upstream server returns an unexpected HTTP status."""

    def __init__(self, status_code: int, message: str, url: str) -> None:
        self.status_code = status_code
        self.url = url
        super().__init__(f"HTTP {status_code} for {url}: {message}")


class BotBlockedError(UpstreamHttpError):
    """Raised when an upstream platform serves an anti-bot challenge or hard block."""


def _append_params(url: str, params: Mapping[str, Any] | None) -> str:
    if not params:
        return url
    parts = urlsplit(url)
    existing = parse_qsl(parts.query, keep_blank_values=True)
    for key, value in params.items():
        if value is not None:
            existing.append((key, str(value)))
    return urlunsplit(parts._replace(query=urlencode(existing)))


def _get_header_ci(headers: Mapping[str, str], name: str) -> str | None:
    target = name.lower()
    for k, v in headers.items():
        if k.lower() == target:
            return v
    return None


def _is_bot_challenge(status_code: int, headers: Mapping[str, str], body_preview: str) -> bool:
    cf_mitigated = _get_header_ci(headers, "cf-mitigated")
    if cf_mitigated and "challenge" in cf_mitigated.lower():
        return True
    aws_waf = _get_header_ci(headers, "x-amzn-waf-action")
    if aws_waf and aws_waf.lower() in {"challenge", "captcha"}:
        return True
    if status_code == 202 and "awswaf" in body_preview.lower():
        return True
    if status_code == 403:
        lower = body_preview.lower()
        markers = ("<html", "cf-browser-verification", "attention required", "just a moment", "captcha")
        return any(m in lower for m in markers)
    return False


class QuickCheckHttpClient:
    """Async HTTP wrapper around impit with TLS impersonation, retries, and concurrency control."""

    def __init__(self, settings: Settings | None = None, *, enable_http3: bool = False) -> None:
        self.settings = settings or get_settings()
        self.enable_http3 = enable_http3
        self._semaphore = asyncio.Semaphore(self.settings.adapter_concurrency_limit)
        self._client: AsyncClient | None = None

    def _get_client(self) -> AsyncClient:
        if self._client is None:
            kwargs: dict[str, Any] = {
                "browser": self.settings.impit_browser_profile,
                "follow_redirects": True,
                "timeout": self.settings.request_timeout_seconds,
            }
            if self.settings.proxy_url:
                kwargs["proxy"] = self.settings.proxy_url
            elif self.enable_http3:
                kwargs["http3"] = True
            self._client = AsyncClient(**kwargs)
        return self._client

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        json_body: Any | None = None,
        data: str | bytes | None = None,
        retry_on_statuses: tuple[int, ...] = (429, 500, 502, 503, 504),
    ) -> Any:
        target_url = _append_params(url, params)
        req_headers = dict(headers) if headers else {}
        body: str | bytes | None = data

        if json_body is not None:
            if data is not None:
                raise ValueError("Pass either json_body or data, not both.")
            body = json.dumps(json_body)
            if _get_header_ci(req_headers, "content-type") is None:
                req_headers["Content-Type"] = "application/json"

        max_attempts = 1 + self.settings.max_retries
        last_exc: Exception | None = None

        async with self._semaphore:
            client = self._get_client()
            for attempt in range(1, max_attempts + 1):
                try:
                    method_upper = method.upper()
                    if method_upper == "GET":
                        resp = await client.get(target_url, headers=req_headers)
                    elif method_upper == "POST":
                        resp = await client.post(target_url, headers=req_headers, content=body)
                    else:
                        raise ValueError(f"Unsupported HTTP method: {method}")

                    status = int(resp.status_code)
                    resp_headers = getattr(resp, "headers", None) or {}
                    text_preview = resp.text[:500] if (status >= 400 or status == 202) else ""

                    if _is_bot_challenge(status, resp_headers, text_preview):
                        raise BotBlockedError(status, "Anti-bot challenge detected", target_url)

                    if status in retry_on_statuses and attempt < max_attempts:
                        retry_after = _get_header_ci(resp_headers, "retry-after")
                        delay = float(retry_after) if retry_after and retry_after.isdigit() else 0.4 * (2 ** (attempt - 1))
                        delay = min(delay, 5.0) + random.uniform(0.05, 0.25)
                        logger.warning(
                            "Transient HTTP %s from %s (attempt %d/%d); retrying in %.2fs",
                            status,
                            target_url,
                            attempt,
                            max_attempts,
                            delay,
                        )
                        await asyncio.sleep(delay)
                        continue

                    if status >= 400:
                        if status == 429:
                            raise BotBlockedError(status, "Rate limited after retries", target_url)
                        raise UpstreamHttpError(status, text_preview.strip() or "Request failed", target_url)

                    return resp

                except BotBlockedError:
                    raise
                except UpstreamHttpError:
                    raise
                except Exception as exc:  # noqa: BLE001 - retry impit FFI/transport errors
                    last_exc = exc
                    if attempt >= max_attempts:
                        break
                    delay = min(0.4 * (2 ** (attempt - 1)), 4.0) + random.uniform(0.05, 0.25)
                    logger.warning(
                        "Network error on %s (%s, attempt %d/%d); retrying in %.2fs",
                        target_url,
                        type(exc).__name__,
                        attempt,
                        max_attempts,
                        delay,
                    )
                    await asyncio.sleep(delay)

        raise HttpClientError(f"Request failed after {max_attempts} attempts for {target_url}: {last_exc}") from last_exc

    async def get_json(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        resp = await self.request("GET", url, params=params, headers=headers)
        return resp.json()

    async def post_json(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        json_body: Any | None = None,
    ) -> Any:
        resp = await self.request("POST", url, params=params, headers=headers, json_body=json_body)
        return resp.json()

    async def close(self) -> None:
        if self._client is None:
            return
        client = self._client
        self._client = None
        # Note: impit 0.15.4 AsyncClient does not expose a full runtime shutdown hook yet
        aclose = getattr(client, "aclose", None)
        if callable(aclose):
            result = aclose()
            if asyncio.iscoroutine(result):
                await result
        else:
            close_fn = getattr(client, "close", None)
            if callable(close_fn):
                close_fn()