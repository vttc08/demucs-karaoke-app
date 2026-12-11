"""Shared lyrics lookup contracts and payload types."""
from __future__ import annotations

import importlib.metadata
import logging
from dataclasses import dataclass
from typing import Any, Optional, Protocol, TypeAlias
from urllib.parse import urlparse

import httpx as httpx

from config import settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class InferredSong:
    """Best-effort normalized metadata used for lyrics lookup."""

    title: str
    artist: Optional[str]
    source: str
    duration: int | None = None  # Known recording length in seconds.


@dataclass(frozen=True)
class LyricsAlternative:
    """Optional representation of the same lookup result in another format."""

    lyrics: str
    format: str
    provider: str
    is_synced: bool


@dataclass(frozen=True)
class LyricsPayload:
    """Lyrics text plus source metadata."""

    lyrics: str
    is_synced: bool
    provider: str
    inferred_song: InferredSong
    provider_score: float | None = None
    provider_details: dict[str, Any] | None = None
    alternatives: tuple[LyricsAlternative, ...] = ()
    # Optional recording ID; when set, the resolver can add a word-timed TTML
    # upgrade from the lyrics-storage service (services.lyrics_upgrades).
    isrc: Optional[str] = None
    isrc_ttml_attempted: bool = False


LyricsResult: TypeAlias = LyricsPayload | str | None


class SongMetadataInferrer(Protocol):
    """Infers normalized title/artist from noisy YouTube metadata."""

    async def infer(self, title: str, artist: Optional[str] = None) -> InferredSong:
        """Return normalized title/artist inference.

        Implementations may also accept ``channel: Optional[str]`` (the YouTube
        uploader) and ``duration: Optional[int]`` (seconds), both evidence only;
        callers pass them only when known.
        """


class LyricsProvider(Protocol):
    """Provider contract for fetching lyrics."""

    name: str

    async def fetch(
        self,
        inferred_song: InferredSong,
        **kwargs: Any,
    ) -> LyricsResult:
        """Fetch lyrics for inferred metadata."""


def _client_version() -> str:
    try:
        return importlib.metadata.version("karaoke")
    except importlib.metadata.PackageNotFoundError:
        return "0"


# Identifies the app to keyless APIs (LRCLIB grants identified clients a higher
# allowance). It carries no user or host details.
CLIENT_USER_AGENT = f"DMKaraoke/{_client_version()} (+https://github.com/vttc08/demucs-karaoke-app)"

# Proxy schemes httpx can use (SOCKS needs the ``socksio`` package from ``httpx[socks]``).
# yt-dlp also accepts socks4/socks4a, which httpx rejects.
HTTPX_PROXY_SCHEMES = frozenset({"http", "https", "socks5", "socks5h"})
_warned_proxy_schemes: set[str] = set()


def build_httpx_client_kwargs(timeout: Any) -> dict[str, Any]:
    """Build common HTTP client kwargs for outbound lyrics provider requests.

    Uses ``YTDLP_PROXY_URL`` when httpx supports its scheme. An unsupported
    scheme (socks4/socks4a) is logged once and requests go direct, rather than
    every lyrics and metadata request failing at client construction.
    """
    kwargs: dict[str, Any] = {"timeout": timeout}
    proxy_url = settings.ytdlp_proxy_url.strip()
    if proxy_url:
        scheme = urlparse(proxy_url).scheme.lower()
        if scheme in HTTPX_PROXY_SCHEMES:
            kwargs["proxy"] = proxy_url
        elif scheme not in _warned_proxy_schemes:
            _warned_proxy_schemes.add(scheme)
            logger.warning(
                "Proxy scheme not supported for lyrics/metadata HTTP requests scheme=%s; connecting directly",
                scheme,
            )
    return kwargs
