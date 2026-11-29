"""Per-provider rate limiting, cooldowns and safe JSON requests for keyless APIs.

Online lookups must fail fast: a provider that is rate limited, cooling down
after errors, or out of tokens is skipped instead of delaying the result.
"""
from __future__ import annotations

import logging
import random
import time
from typing import Any, Callable, Mapping, Optional

from services import lyrics_types as ls_module

logger = logging.getLogger(__name__)

AUTH = "auth"
RATE_LIMITED = "rate_limited"
SERVER = "server"
TIMEOUT = "timeout"
BAD_RESPONSE = "bad_response"

_AUTH_COOLDOWN_SECONDS = 3600.0
_DEFAULT_RATE_LIMIT_COOLDOWN_SECONDS = 60.0
_SERVER_BASE_COOLDOWN_SECONDS = 30.0
_SERVER_MAX_COOLDOWN_SECONDS = 300.0
# Retry-After is honoured in full up to a day (a guard against nonsense values).
_MAX_RETRY_AFTER_SECONDS = 86400.0
_RETRY_AFTER_JITTER = 0.3


class ProviderError(Exception):
    """A classified provider failure. The message never contains URLs or secrets."""

    def __init__(self, kind: str, *, status: Optional[int] = None, retry_after: Optional[float] = None):
        super().__init__(kind if status is None else f"{kind} (HTTP {status})")
        self.kind = kind
        self.status = status
        self.retry_after = retry_after


class ProviderUnavailable(ProviderError):
    """Raised locally (cooldown or no rate-limit token); never starts a new cooldown."""

    def __init__(self, reason: str, *, retry_after: Optional[float] = None):
        super().__init__(RATE_LIMITED, retry_after=retry_after)
        self.reason = reason


class TokenBucket:
    """Non-blocking token bucket: ``try_acquire`` never waits."""

    def __init__(self, rate_per_second: float, burst: int, clock: Callable[[], float] = time.monotonic):
        self.rate = float(rate_per_second)
        self.capacity = float(max(1, burst))
        self._tokens = self.capacity
        self._clock = clock
        self._updated = clock()

    def reset(self) -> None:
        self._tokens = self.capacity
        self._updated = self._clock()

    def _refill(self) -> None:
        now = self._clock()
        elapsed = max(0.0, now - self._updated)
        self._updated = now
        self._tokens = min(self.capacity, self._tokens + elapsed * self.rate)

    def try_acquire(self) -> bool:
        self._refill()
        if self._tokens >= 1.0:
            self._tokens -= 1.0
            return True
        return False

    def seconds_until_token(self) -> float:
        self._refill()
        if self._tokens >= 1.0 or self.rate <= 0:
            return 0.0
        return (1.0 - self._tokens) / self.rate


class ProviderHealth:
    """Tracks cooldowns after errors so a failing provider is skipped, not retried."""

    def __init__(self, name: str, clock: Callable[[], float] = time.monotonic, rng: Callable[[], float] = random.random):
        self.name = name
        self._clock = clock
        self._rng = rng
        self._cooldown_until = 0.0
        self._consecutive_server_errors = 0
        self.last_error_kind: Optional[str] = None

    def reset(self) -> None:
        self._cooldown_until = 0.0
        self._consecutive_server_errors = 0
        self.last_error_kind = None

    def available(self) -> bool:
        return self._clock() >= self._cooldown_until

    def cooldown_remaining(self) -> float:
        return max(0.0, self._cooldown_until - self._clock())

    def record_success(self) -> None:
        self._consecutive_server_errors = 0
        self.last_error_kind = None

    def record_error(self, error: ProviderError) -> float:
        """Start a cooldown for ``error`` and return its length in seconds."""
        if error.kind == BAD_RESPONSE:
            # A rejected or undecodable reply is specific to one query; keep the provider.
            self.last_error_kind = error.kind
            logger.warning("Provider bad response provider=%s status=%s", self.name, error.status)
            return 0.0
        if error.kind == AUTH:
            seconds = _AUTH_COOLDOWN_SECONDS
        elif error.kind == RATE_LIMITED:
            base = error.retry_after if error.retry_after is not None else _DEFAULT_RATE_LIMIT_COOLDOWN_SECONDS
            base = min(max(0.0, base), _MAX_RETRY_AFTER_SECONDS)
            seconds = base * (1.0 + _RETRY_AFTER_JITTER * self._rng())
        else:
            self._consecutive_server_errors += 1
            seconds = min(
                _SERVER_MAX_COOLDOWN_SECONDS,
                _SERVER_BASE_COOLDOWN_SECONDS * (2 ** (self._consecutive_server_errors - 1)),
            )
            if error.retry_after is not None:
                seconds = max(seconds, min(error.retry_after, _MAX_RETRY_AFTER_SECONDS))
        self._cooldown_until = max(self._cooldown_until, self._clock() + seconds)
        self.last_error_kind = error.kind
        logger.warning(
            "Provider cooling down provider=%s kind=%s status=%s seconds=%.0f",
            self.name,
            error.kind,
            error.status,
            seconds,
        )
        return seconds


def parse_retry_after(value: Optional[str]) -> Optional[float]:
    """Parse a delta-seconds ``Retry-After`` header; HTTP dates fall back to the default."""
    if not value:
        return None
    try:
        seconds = float(value.strip())
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


def default_timeout() -> Any:
    """Short timeouts for interactive metadata lookups."""
    return ls_module.httpx.Timeout(2.5, connect=1.5)


async def request_json(
    client: Any,
    url: str,
    *,
    params: Optional[Mapping[str, Any]] = None,
    headers: Optional[Mapping[str, str]] = None,
) -> Any:
    """GET ``url`` and decode JSON, mapping failures to ``ProviderError``.

    The raised error carries only a kind and status code: httpx exception text
    includes the full URL, which may contain API keys, so it is never logged.
    """
    httpx = ls_module.httpx
    try:
        response = await client.get(url, params=params, headers=headers)
    except httpx.TimeoutException:
        raise ProviderError(TIMEOUT) from None
    except httpx.HTTPError:
        raise ProviderError(SERVER) from None

    status = response.status_code
    retry_after = parse_retry_after(response.headers.get("retry-after"))
    if status == 429:
        raise ProviderError(RATE_LIMITED, status=status, retry_after=retry_after)
    if status in (401, 403):
        raise ProviderError(AUTH, status=status)
    if status >= 500:
        raise ProviderError(SERVER, status=status, retry_after=retry_after)
    if status >= 400:
        raise ProviderError(BAD_RESPONSE, status=status)
    try:
        return response.json()
    except ValueError:
        raise ProviderError(BAD_RESPONSE, status=status) from None


def describe_http_error(exc: BaseException) -> str:
    """Loggable summary of an httpx error without its URL (which may hold tokens)."""
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None) if response is not None else None
    name = type(exc).__name__
    return f"{name} status={status}" if status is not None else name
