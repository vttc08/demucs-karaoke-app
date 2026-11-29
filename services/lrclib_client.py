"""Shared LRCLIB search client used by metadata inference and lyrics lookup.

Both callers go through one rate limiter, one cooldown tracker and one short
TTL cache, so a metadata search followed by the lyrics search for the same
query costs one request, and a 429 pauses every LRCLIB caller.

LRCLIB (https://lrclib.net/docs) documents roughly 90 requests/minute per IP
for identified clients, ~180/minute per IP with a public ``Lrclib-App-Id``, and
~6,000/minute app-wide with a server-side ``Lrclib-Api-Key``; clients must
honour ``Retry-After`` on 429. The limits below stay well under each tier.

Optional credentials come from ``LRCLIB_APP_ID`` / ``LRCLIB_API_KEY``. When
LRCLIB rejects them (401), the client logs a warning once, stops sending them
for the rest of the process and repeats the request anonymously.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import OrderedDict
from typing import Any, Callable, Optional

from config import settings
from services import lyrics_types as ls_module
from services.rate_limit import (
    AUTH,
    BAD_RESPONSE,
    ProviderError,
    ProviderHealth,
    ProviderUnavailable,
    TokenBucket,
    default_timeout,
    request_json,
)

logger = logging.getLogger(__name__)

_CACHE_TTL_SECONDS = 600.0
_CACHE_MAX_ENTRIES = 256

ANONYMOUS = "anonymous"
APP_ID = "app_id"
API_KEY = "api_key"
# tier -> (requests per second, burst, searches in flight)
_TIER_LIMITS = {
    ANONYMOUS: (1.0, 4, 1),  # documented ~90/min for identified clients
    APP_ID: (2.5, 5, 1),  # documented ~180/min per IP
    API_KEY: (10.0, 10, 4),  # documented ~6,000/min app-wide
}


class LrclibClient:
    def __init__(
        self,
        *,
        rate_per_second: Optional[float] = None,
        burst: Optional[int] = None,
        clock: Callable[[], float] = time.monotonic,
        cache_ttl_seconds: float = _CACHE_TTL_SECONDS,
        app_id: Optional[str] = None,
        api_key: Optional[str] = None,
    ):
        """``rate_per_second``/``burst`` override every tier (tests); ``app_id``/``api_key``
        override the settings (``None`` reads ``LRCLIB_APP_ID``/``LRCLIB_API_KEY``)."""
        self._clock = clock
        self._rate_override = rate_per_second
        self._burst_override = burst
        self._app_id = app_id
        self._api_key = api_key
        self._rejected: Optional[tuple[str, str]] = None
        self._buckets: dict[str, TokenBucket] = {}
        self.health = ProviderHealth("lrclib", clock=clock)
        self._cache_ttl = cache_ttl_seconds
        self._cache: OrderedDict[tuple[str, str], tuple[float, list[dict]]] = OrderedDict()
        self._slots_key: Optional[tuple[asyncio.AbstractEventLoop, int]] = None
        self._slots_obj: Optional[asyncio.Semaphore] = None

    def reset(self) -> None:
        """Clear cache, cooldown, tokens and rejected credentials (tests and benchmarks)."""
        self._cache.clear()
        self._buckets.clear()
        self._rejected = None
        self.health.reset()

    def _credentials(self) -> tuple[str, str]:
        app_id = settings.lrclib_app_id if self._app_id is None else self._app_id
        api_key = settings.lrclib_api_key if self._api_key is None else self._api_key
        credentials = ((app_id or "").strip(), (api_key or "").strip())
        if credentials == self._rejected:
            return "", ""
        return credentials

    def tier(self) -> str:
        app_id, api_key = self._credentials()
        if api_key:
            return API_KEY
        return APP_ID if app_id else ANONYMOUS

    @property
    def bucket(self) -> TokenBucket:
        """Token bucket for the current credential tier."""
        tier = self.tier()
        bucket = self._buckets.get(tier)
        if bucket is None:
            rate, burst, _ = _TIER_LIMITS[tier]
            if self._rate_override is not None:
                rate = self._rate_override
                burst = self._burst_override if self._burst_override is not None else 4
            elif self._burst_override is not None:
                burst = self._burst_override
            bucket = self._buckets[tier] = TokenBucket(rate, burst, clock=self._clock)
        return bucket

    def headers(self) -> dict[str, str]:
        """Request headers; never log them, ``Lrclib-Api-Key`` is a secret."""
        headers = {"User-Agent": ls_module.CLIENT_USER_AGENT}
        app_id, api_key = self._credentials()
        if app_id:
            headers["Lrclib-App-Id"] = app_id
        if api_key:
            headers["Lrclib-Api-Key"] = api_key
        return headers

    def unavailable_reason(self, query: str, base_url: Optional[str] = None) -> Optional[str]:
        """Why a zero-wait search would be skipped right now, without consuming a token."""
        if self.cached(query, base_url) is not None:
            return None
        if not self.health.available():
            return "cooldown"
        if self.bucket.seconds_until_token() > 0:
            return "rate_limit"
        if self._slots_obj is not None and self._slots_obj.locked():
            return "busy"
        return None

    def cached(self, query: str, base_url: Optional[str] = None) -> Optional[list[dict]]:
        key = (self._base(base_url), query)
        entry = self._cache.get(key)
        if entry is None:
            return None
        expires, rows = entry
        if self._clock() >= expires:
            self._cache.pop(key, None)
            return None
        return rows

    async def search(
        self,
        query: str,
        *,
        base_url: Optional[str] = None,
        wait_seconds: float = 0.0,
        timeout: Any = None,
    ) -> list[dict]:
        """Return ``/api/search?q=`` rows, raising ``ProviderError`` on failure.

        ``wait_seconds`` bounds how long to wait for a rate-limit token; metadata
        inference passes 0 (skip when busy), lyrics lookup waits briefly.
        """
        rows = self.cached(query, base_url)
        if rows is not None:
            return rows
        if not self.health.available():
            raise ProviderUnavailable("cooldown", retry_after=self.health.cooldown_remaining())

        # LRCLIB asks for sequential requests: one search in flight per process
        # (a few with a server-side API key, whose limit is app-wide).
        slots = self._slots()
        if slots.locked() and wait_seconds <= 0:
            raise ProviderUnavailable("busy")
        try:
            await asyncio.wait_for(slots.acquire(), timeout=max(wait_seconds, 0.0) or None)
        except asyncio.TimeoutError:
            raise ProviderUnavailable("busy") from None
        try:
            # Re-check after waiting: another caller may have cached this query
            # or hit a 429 (whose Retry-After must be honoured) meanwhile.
            rows = self.cached(query, base_url)
            if rows is not None:
                return rows
            if not self.health.available():
                raise ProviderUnavailable("cooldown", retry_after=self.health.cooldown_remaining())
            await self._acquire(wait_seconds)
            if not self.health.available():
                raise ProviderUnavailable("cooldown", retry_after=self.health.cooldown_remaining())

            base = self._base(base_url)
            async with ls_module.httpx.AsyncClient(
                **ls_module.build_httpx_client_kwargs(timeout=timeout or default_timeout())
            ) as client:
                try:
                    payload = await self._get_search(client, base, query, wait_seconds)
                except ProviderUnavailable:
                    raise
                except ProviderError as error:
                    self.health.record_error(error)
                    raise
            self.health.record_success()
            if not isinstance(payload, list):
                raise ProviderError(BAD_RESPONSE)
            rows = [row for row in payload if isinstance(row, dict)]
            self._store((base, query), rows)
            return rows
        finally:
            slots.release()

    async def _get_search(self, client: Any, base: str, query: str, wait_seconds: float) -> Any:
        credentials = self._credentials()
        try:
            return await request_json(client, f"{base}/api/search", params={"q": query}, headers=self.headers())
        except ProviderError as error:
            if error.kind != AUTH or credentials == ("", ""):
                raise
        # Invalid, revoked or mismatched app credentials: fall back to anonymous access.
        self._rejected = credentials
        logger.warning(
            "LRCLIB rejected the configured app credentials; continuing without them "
            "(check LRCLIB_APP_ID / LRCLIB_API_KEY)"
        )
        await self._acquire(wait_seconds)
        return await request_json(client, f"{base}/api/search", params={"q": query}, headers=self.headers())

    def _slots(self) -> asyncio.Semaphore:
        # asyncio primitives bind to one event loop; keep one per running loop and tier size.
        loop = asyncio.get_running_loop()
        size = _TIER_LIMITS[self.tier()][2]
        if self._slots_key != (loop, size):
            self._slots_key = (loop, size)
            self._slots_obj = asyncio.Semaphore(size)
        return self._slots_obj

    async def _acquire(self, wait_seconds: float) -> None:
        if self.bucket.try_acquire():
            return
        delay = self.bucket.seconds_until_token()
        if delay > wait_seconds:
            raise ProviderUnavailable("rate_limit", retry_after=delay)
        await asyncio.sleep(delay)
        if not self.bucket.try_acquire():
            raise ProviderUnavailable("rate_limit")

    def _store(self, key: tuple[str, str], rows: list[dict]) -> None:
        self._cache[key] = (self._clock() + self._cache_ttl, rows)
        self._cache.move_to_end(key)
        while len(self._cache) > _CACHE_MAX_ENTRIES:
            self._cache.popitem(last=False)

    @staticmethod
    def _base(base_url: Optional[str]) -> str:
        return (base_url or settings.lrclib_api_url).rstrip("/")


lrclib_client = LrclibClient()
