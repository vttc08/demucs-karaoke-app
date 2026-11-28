"""Shared LRCLIB search client used by metadata inference and lyrics lookup.

Both callers go through one rate limiter, one cooldown tracker and one short
TTL cache, so a metadata search followed by the lyrics search for the same
query costs one request, and a 429 pauses every LRCLIB caller.

LRCLIB documents roughly 90 requests/minute per IP for identified clients and
requires honouring ``Retry-After`` (https://lrclib.net/docs).
"""
from __future__ import annotations

import asyncio
import time
from collections import OrderedDict
from typing import Any, Callable, Optional

from config import settings
from services import lyrics_types as ls_module
from services.rate_limit import (
    BAD_RESPONSE,
    ProviderError,
    ProviderHealth,
    ProviderUnavailable,
    TokenBucket,
    default_timeout,
    request_json,
)

_CACHE_TTL_SECONDS = 600.0
_CACHE_MAX_ENTRIES = 256


class LrclibClient:
    def __init__(
        self,
        *,
        rate_per_second: float = 1.0,
        burst: int = 4,
        clock: Callable[[], float] = time.monotonic,
        cache_ttl_seconds: float = _CACHE_TTL_SECONDS,
    ):
        self._clock = clock
        self.bucket = TokenBucket(rate_per_second, burst, clock=clock)
        self.health = ProviderHealth("lrclib", clock=clock)
        self._cache_ttl = cache_ttl_seconds
        self._cache: OrderedDict[tuple[str, str], tuple[float, list[dict]]] = OrderedDict()
        self._lock_loop: Optional[asyncio.AbstractEventLoop] = None
        self._lock_obj: Optional[asyncio.Lock] = None

    def reset(self) -> None:
        """Clear cache, cooldown and tokens (tests and benchmarks)."""
        self._cache.clear()
        self.bucket.reset()
        self.health.reset()

    def headers(self) -> dict[str, str]:
        return {"User-Agent": ls_module.CLIENT_USER_AGENT}

    def unavailable_reason(self, query: str, base_url: Optional[str] = None) -> Optional[str]:
        """Why a zero-wait search would be skipped right now, without consuming a token."""
        if self.cached(query, base_url) is not None:
            return None
        if not self.health.available():
            return "cooldown"
        if self.bucket.seconds_until_token() > 0:
            return "rate_limit"
        if self._lock_obj is not None and self._lock_obj.locked():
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

        # LRCLIB asks for sequential requests: one search in flight per process.
        lock = self._lock()
        if lock.locked() and wait_seconds <= 0:
            raise ProviderUnavailable("busy")
        try:
            await asyncio.wait_for(lock.acquire(), timeout=max(wait_seconds, 0.0) or None)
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
                    payload = await request_json(
                        client, f"{base}/api/search", params={"q": query}, headers=self.headers()
                    )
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
            lock.release()

    def _lock(self) -> asyncio.Lock:
        # asyncio.Lock binds to one event loop; keep one per running loop.
        loop = asyncio.get_running_loop()
        if self._lock_loop is not loop:
            self._lock_loop = loop
            self._lock_obj = asyncio.Lock()
        return self._lock_obj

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
