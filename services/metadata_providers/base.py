"""Base contract for online song-metadata providers.

Providers only perform the HTTP call and map the response to candidates.
Acceptance (the evidence gate), concurrency and fallbacks live in
``services.metadata_resolver`` so every provider is judged the same way.
"""
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, Optional

from services.rate_limit import ProviderError, ProviderHealth, ProviderUnavailable, TokenBucket


@dataclass(frozen=True)
class MetadataCandidate:
    title: str
    artist: str
    duration: Optional[int]
    rank: int
    provider: str


class MetadataProvider(ABC):
    """A keyless (or key-optional) search API returning song candidates.

    ``priority`` breaks ties between equally scored matches (lower wins).
    """

    name: str = ""
    priority: int = 100

    def __init__(self, *, rate_per_second: float, burst: int, clock: Callable[[], float] = time.monotonic):
        self.bucket = TokenBucket(rate_per_second, burst, clock=clock)
        self.health = ProviderHealth(self.name, clock=clock)

    def enabled(self) -> bool:
        """Whether settings/credentials allow this provider at all."""
        return True

    def unavailable_reason(self, query: str) -> Optional[str]:
        """Return why the provider must be skipped now (no awaiting), or ``None``."""
        if not self.enabled():
            return "disabled"
        if not self.health.available():
            return "cooldown"
        if self.bucket.seconds_until_token() > 0:
            return "rate_limit"
        return None

    async def lookup(self, query: str) -> list[MetadataCandidate]:
        """Rate-limited search that records success/failure on ``health``."""
        if not self.health.available():
            raise ProviderUnavailable("cooldown", retry_after=self.health.cooldown_remaining())
        if not self.bucket.try_acquire():
            raise ProviderUnavailable("rate_limit")
        try:
            candidates = await self.search(query)
        except ProviderUnavailable:
            raise
        except ProviderError as error:
            self.health.record_error(error)
            raise
        self.health.record_success()
        return candidates

    @abstractmethod
    async def search(self, query: str) -> list[MetadataCandidate]:
        """Perform one search request; raise ``ProviderError`` on failure."""


def to_int(value: object) -> Optional[int]:
    try:
        number = int(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None
