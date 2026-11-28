"""Online metadata providers used when the local title parse is not confident."""
from __future__ import annotations

from services.metadata_providers.base import MetadataCandidate, MetadataProvider
from services.metadata_providers.deezer import DeezerMetadataProvider
from services.metadata_providers.lastfm import LastFmMetadataProvider
from services.metadata_providers.lrclib import LrclibMetadataProvider
from services.metadata_providers.ytmusic import YTMusicMetadataProvider

# Module-level instances so rate limits and cooldowns persist across requests.
deezer_provider = DeezerMetadataProvider()
lastfm_provider = LastFmMetadataProvider()
lrclib_metadata_provider = LrclibMetadataProvider()
ytmusic_provider = YTMusicMetadataProvider()


def default_metadata_providers() -> list[MetadataProvider]:
    """All known providers in priority order; each decides ``enabled()`` itself."""
    return [deezer_provider, lastfm_provider, lrclib_metadata_provider, ytmusic_provider]


def reset_metadata_provider_state() -> None:
    """Clear rate-limit tokens, cooldowns and the LRCLIB cache (tests and benchmarks)."""
    from services.lrclib_client import lrclib_client

    lrclib_client.reset()
    for provider in (deezer_provider, lastfm_provider, ytmusic_provider):
        provider.bucket.reset()
        provider.health.reset()


__all__ = [
    "reset_metadata_provider_state",
    "MetadataCandidate",
    "MetadataProvider",
    "DeezerMetadataProvider",
    "LastFmMetadataProvider",
    "LrclibMetadataProvider",
    "YTMusicMetadataProvider",
    "default_metadata_providers",
]
