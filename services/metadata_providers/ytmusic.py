"""YouTube Music search via the unofficial ``ytmusicapi`` package (optional extra).

Off by default: it scrapes an internal API, so it can break without notice.
It runs in a worker thread: when the race cancels it, the thread finishes its
in-flight request in the background (the result is discarded).
Enable with ``METADATA_PROVIDER_YTMUSIC_ENABLED=true`` after
``uv sync --extra ytmusic``.
"""
from __future__ import annotations

import asyncio
import importlib.util
import logging
from typing import Any, Optional

from config import settings
from services.metadata_providers.base import MetadataCandidate, MetadataProvider, to_int
from services.rate_limit import SERVER, ProviderError

logger = logging.getLogger(__name__)


def _requests_proxies() -> Optional[dict[str, str]]:
    """``YTDLP_PROXY_URL`` in ``requests`` form (ytmusicapi uses requests).

    HTTP(S) proxies work as-is; SOCKS needs PySocks, which is not installed,
    so SOCKS/other proxies are not applied (logged once).
    """
    proxy = settings.ytdlp_proxy_url.strip()
    if not proxy:
        return None
    scheme = proxy.split("://", 1)[0].lower()
    if scheme in ("http", "https"):
        return {"http": proxy, "https": proxy}
    logger.warning("YTMusic provider cannot use proxy scheme=%s; requests go direct", scheme)
    return None


class YTMusicMetadataProvider(MetadataProvider):
    name = "ytmusic"
    priority = 40

    def __init__(self, client_factory: Optional[Any] = None, **kwargs):
        super().__init__(rate_per_second=kwargs.pop("rate_per_second", 2.0), burst=kwargs.pop("burst", 3), **kwargs)
        self._client_factory = client_factory
        self._client: Any = None

    def enabled(self) -> bool:
        if not settings.metadata_provider_ytmusic_enabled:
            return False
        return self._client_factory is not None or importlib.util.find_spec("ytmusicapi") is not None

    def _get_client(self) -> Any:
        if self._client is None:
            if self._client_factory is not None:
                self._client = self._client_factory()
            else:
                from ytmusicapi import YTMusic

                proxies = _requests_proxies()
                self._client = YTMusic(proxies=proxies) if proxies else YTMusic()
        return self._client

    def _search_sync(self, query: str) -> list[dict]:
        return list(self._get_client().search(query, filter="songs", limit=10) or [])

    async def search(self, query: str) -> list[MetadataCandidate]:
        try:
            rows = await asyncio.to_thread(self._search_sync, query)
        except Exception:
            # ytmusicapi raises assorted exceptions whose text may include URLs.
            logger.warning("YTMusic search failed query_length=%s", len(query))
            raise ProviderError(SERVER) from None
        candidates = []
        for rank, row in enumerate(row for row in rows[:10] if isinstance(row, dict)):
            title = str(row.get("title") or "").strip()
            artists = [
                str(item.get("name") or "").strip()
                for item in row.get("artists") or []
                if isinstance(item, dict) and str(item.get("name") or "").strip()
            ]
            if title and artists:
                candidates.append(
                    MetadataCandidate(title, ", ".join(artists), to_int(row.get("duration_seconds")), rank, self.name)
                )
        return candidates
