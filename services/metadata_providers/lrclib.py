"""LRCLIB search as a metadata source, sharing the lyrics client's cache and limits."""
from __future__ import annotations

from typing import Optional

from config import settings
from services.lrclib_client import LrclibClient, lrclib_client
from services.metadata_providers.base import MetadataCandidate, MetadataProvider, to_int
from services.rate_limit import ProviderUnavailable


class LrclibMetadataProvider(MetadataProvider):
    name = "lrclib"
    priority = 30

    def __init__(self, client: Optional[LrclibClient] = None):
        # Limits and health belong to the shared client; the base bucket is unused.
        super().__init__(rate_per_second=1.0, burst=1)
        self.client = client or lrclib_client
        self.health = self.client.health

    @property
    def bucket(self):
        # The shared client's bucket follows its credential tier.
        return self.client.bucket

    @bucket.setter
    def bucket(self, _value) -> None:
        pass

    def enabled(self) -> bool:
        return bool(settings.metadata_provider_lrclib_enabled and settings.lyrics_provider_lrclib_enabled)

    def unavailable_reason(self, query: str) -> Optional[str]:
        if not self.enabled():
            return "disabled"
        return self.client.unavailable_reason(query)

    async def lookup(self, query: str) -> list[MetadataCandidate]:
        # The client applies its own cache, token bucket and cooldown bookkeeping.
        return await self.search(query)

    async def search(self, query: str) -> list[MetadataCandidate]:
        rows = await self.client.search(query, wait_seconds=0.0)
        candidates = []
        for rank, row in enumerate(rows[:10]):
            title = str(row.get("trackName") or row.get("name") or "").strip()
            artist = str(row.get("artistName") or "").strip()
            if title and artist:
                candidates.append(MetadataCandidate(title, artist, to_int(row.get("duration")), rank, self.name))
        return candidates


__all__ = ["LrclibMetadataProvider", "ProviderUnavailable"]
