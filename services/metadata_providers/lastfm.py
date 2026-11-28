"""Last.fm ``track.search`` (needs ``LASTFM_API_KEY``; Pro-only from 2026-12-01)."""
from __future__ import annotations

from typing import Callable

from config import settings
from services import lyrics_types as ls_module
from services.metadata_providers.base import MetadataCandidate, MetadataProvider
from services.rate_limit import AUTH, BAD_RESPONSE, RATE_LIMITED, SERVER, ProviderError, default_timeout, request_json

_API_URL = "https://ws.audioscrobbler.com/2.0/"
# https://www.last.fm/api/errorcodes
_AUTH_ERRORS = {4, 9, 10, 14, 26}
_RATE_LIMIT_ERRORS = {29}
_SERVER_ERRORS = {8, 11, 16}


class LastFmMetadataProvider(MetadataProvider):
    name = "lastfm"
    priority = 20

    def __init__(self, api_key: Callable[[], str] = lambda: settings.lastfm_api_key, **kwargs):
        super().__init__(rate_per_second=kwargs.pop("rate_per_second", 4.0), burst=kwargs.pop("burst", 4), **kwargs)
        self._api_key = api_key

    def enabled(self) -> bool:
        return bool((self._api_key() or "").strip())

    async def search(self, query: str) -> list[MetadataCandidate]:
        params = {
            "method": "track.search",
            "track": query,
            "api_key": (self._api_key() or "").strip(),
            "format": "json",
            "limit": 10,
        }
        async with ls_module.httpx.AsyncClient(
            **ls_module.build_httpx_client_kwargs(timeout=default_timeout())
        ) as client:
            payload = await request_json(
                client, _API_URL, params=params, headers={"User-Agent": ls_module.CLIENT_USER_AGENT}
            )
        if not isinstance(payload, dict):
            raise ProviderError(BAD_RESPONSE)
        if "error" in payload:
            code = payload.get("error")
            if code in _AUTH_ERRORS:
                raise ProviderError(AUTH)
            if code in _RATE_LIMIT_ERRORS:
                raise ProviderError(RATE_LIMITED)
            if code in _SERVER_ERRORS:
                raise ProviderError(SERVER)
            raise ProviderError(BAD_RESPONSE)
        tracks = payload.get("results", {}).get("trackmatches", {}).get("track", [])
        if isinstance(tracks, dict):
            tracks = [tracks]
        if not isinstance(tracks, list):
            return []
        candidates = []
        for rank, row in enumerate(row for row in tracks if isinstance(row, dict)):
            title = str(row.get("name") or "").strip()
            artist = str(row.get("artist") or "").strip()
            if title and artist:
                candidates.append(MetadataCandidate(title, artist, None, rank, self.name))
        return candidates
