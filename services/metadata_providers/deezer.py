"""Deezer public search API (keyless; documented quota of 50 requests per 5 s)."""
from __future__ import annotations

from config import settings
from services import lyrics_types as ls_module
from services.metadata_providers.base import MetadataCandidate, MetadataProvider, to_int
from services.rate_limit import BAD_RESPONSE, RATE_LIMITED, ProviderError, default_timeout, request_json

_SEARCH_URL = "https://api.deezer.com/search"
# Deezer reports errors in a 200 body: code 4 is "Quota limit exceeded".
_QUOTA_ERROR_CODE = 4
_QUOTA_COOLDOWN_SECONDS = 5.0


class DeezerMetadataProvider(MetadataProvider):
    name = "deezer"
    priority = 10

    def __init__(self, **kwargs):
        super().__init__(rate_per_second=kwargs.pop("rate_per_second", 8.0), burst=kwargs.pop("burst", 8), **kwargs)

    def enabled(self) -> bool:
        return bool(settings.metadata_provider_deezer_enabled)

    async def search(self, query: str) -> list[MetadataCandidate]:
        async with ls_module.httpx.AsyncClient(
            **ls_module.build_httpx_client_kwargs(timeout=default_timeout())
        ) as client:
            payload = await request_json(
                client,
                _SEARCH_URL,
                params={"q": query, "limit": 10},
                headers={"User-Agent": ls_module.CLIENT_USER_AGENT},
            )
        if not isinstance(payload, dict):
            raise ProviderError(BAD_RESPONSE)
        error = payload.get("error")
        if isinstance(error, dict):
            if error.get("code") == _QUOTA_ERROR_CODE:
                raise ProviderError(RATE_LIMITED, retry_after=_QUOTA_COOLDOWN_SECONDS)
            raise ProviderError(BAD_RESPONSE)
        rows = payload.get("data")
        if not isinstance(rows, list):
            return []
        candidates = []
        for rank, row in enumerate(row for row in rows if isinstance(row, dict)):
            artist = row.get("artist") if isinstance(row.get("artist"), dict) else {}
            title = str(row.get("title") or "").strip()
            artist_name = str(artist.get("name") or "").strip()
            if title and artist_name:
                candidates.append(
                    MetadataCandidate(title, artist_name, to_int(row.get("duration")), rank, self.name)
                )
        return candidates
