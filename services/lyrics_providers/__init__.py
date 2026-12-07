"""Built-in lyrics providers, one module per source.

Each provider only talks to its API and maps the response to a
``LyricsPayload``. Ordering, concurrency, timeouts and upgrades live in
``services.lyrics_resolver``; custom providers are loaded by
``services.lyrics_provider_loader``.
"""
from __future__ import annotations

from services import lyrics_types as ls_module
from services.lyrics_providers.betterlyrics import BetterLyricsProvider
from services.lyrics_providers.binilyrics import BiniLyricsProvider
from services.lyrics_providers.kugou import KugouLyricsProvider
from services.lyrics_providers.lyricsplus import LyricsPlusProvider
from services.lyrics_providers.lrclib import (  # noqa: F401 - re-exported for callers and tests
    _LRCLIB_EARLY_STOP_SCORE,
    _LRCLIB_LYRICS_TOKEN_WAIT_SECONDS,
    LRCLibLyricsProvider,
)
from services.lyrics_providers.musixmatch import (  # noqa: F401 - re-exported for callers and tests
    _ISRC_RE,
    _MUSIXMATCH_BASE_URL,
    _MUSIXMATCH_DISCLAIMER_RE,
    _MUSIXMATCH_PARAMS,
    MusixmatchLyricsProvider,
)
from services.lyrics_providers.netease import (  # noqa: F401 - re-exported for callers and tests
    _NETEASE_CJK_RE,
    _NETEASE_EARLY_STOP_SCORE,
    _NETEASE_MAX_QUERIES,
    _NETEASE_TIMESTAMP_RE,
    NeteaseLyricsProvider,
    _NeteaseSongCandidate,
)



def builtin_lyrics_providers() -> list[ls_module.LyricsProvider]:
    """Fresh instances of every built-in provider (they read settings on init).

    Enabled state, order and the primary provider come from
    ``services.lyrics_provider_config``; providers only report whether they
    are configured (e.g. Musixmatch needs a token).
    """
    return [
        MusixmatchLyricsProvider(), NeteaseLyricsProvider(), LRCLibLyricsProvider(),
        BetterLyricsProvider(), BiniLyricsProvider(), KugouLyricsProvider(), LyricsPlusProvider(),
    ]


__all__ = [
    "builtin_lyrics_providers",
    "ls_module",
    "BetterLyricsProvider",
    "BiniLyricsProvider",
    "KugouLyricsProvider",
    "LyricsPlusProvider",
    "LRCLibLyricsProvider",
    "MusixmatchLyricsProvider",
    "NeteaseLyricsProvider",
]
