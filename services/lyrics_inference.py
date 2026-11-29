"""Lyrics metadata inference utilities."""
from __future__ import annotations

import logging
from typing import Callable, Iterable, Optional

from config import settings
from services import lyrics_types as ls_module
from services.metadata_gate import GateResult, clean_candidate_title
from services.metadata_resolver import MetadataResolver, ResolveTrace
from services.title_parser import HIGH, ParsedTitle, parse_title

logger = logging.getLogger(__name__)


def _default_known_artists() -> Iterable[str]:
    from services.known_artists import known_artists

    return known_artists.get()


class YouTubeTitleInferrer:
    """Infer artist/title from noisy YouTube-style titles.

    The local parser (``services.title_parser``) runs first. A ``high``
    confidence parse is used as-is with no network. Otherwise the online
    resolver races the configured metadata providers (Deezer, LRCLIB, Last.fm
    when a key is set, optional YouTube Music) and accepts only results the
    upload itself supports; when none qualifies the local parse is returned.
    """

    def __init__(
        self,
        lastfm_api_key: str | None = None,
        known_artists_provider: Callable[[], Iterable[str]] = _default_known_artists,
        resolver: Optional[MetadataResolver] = None,
        online: Optional[bool] = None,
    ):
        # Kept for compatibility; Last.fm reads LASTFM_API_KEY via its provider.
        self.lastfm_api_key = (lastfm_api_key or "").strip()
        self._known_artists_provider = known_artists_provider
        self.resolver = resolver or MetadataResolver()
        self._online = online

    def online_enabled(self) -> bool:
        return bool(settings.metadata_inference_online) if self._online is None else self._online

    async def infer(
        self,
        title: str,
        artist: Optional[str] = None,
        channel: Optional[str] = None,
        duration: Optional[int] = None,
    ) -> ls_module.InferredSong:
        song, _parsed, _trace = await self.infer_detailed(title, artist=artist, channel=channel, duration=duration)
        return song

    async def infer_detailed(
        self,
        title: str,
        artist: Optional[str] = None,
        channel: Optional[str] = None,
        duration: Optional[int] = None,
    ) -> tuple[ls_module.InferredSong, Optional[ParsedTitle], Optional[ResolveTrace]]:
        """Like ``infer`` but also returns the local parse and the online trace (for CLIs)."""
        base_title = title.strip()
        normalized_artist = self._normalize_artist(artist)
        if not base_title:
            return ls_module.InferredSong(title="", artist=normalized_artist, source="input"), None, None

        known = tuple(self._known_artists())
        parsed = parse_title(
            base_title,
            channel=channel,
            artist_hint=normalized_artist,
            known_artists=known,
        )
        logger.debug(
            "Parsed title metadata confidence=%s reasons=%s input_length=%s has_channel=%s has_duration=%s",
            parsed.confidence,
            ",".join(parsed.reasons),
            len(base_title),
            bool(channel),
            bool(duration),
        )

        if parsed.confidence != HIGH and self.online_enabled():
            match, trace = await self.resolver.resolve(
                parsed,
                raw_title=base_title,
                channel=channel,
                duration=duration,
                known_artists=known,
            )
            if match is not None:
                logger.info(
                    "Metadata inferred online provider=%s level=%s confidence=%s elapsed_ms=%s",
                    match.candidate.provider,
                    match.level,
                    parsed.confidence,
                    trace.elapsed_ms,
                )
                return self._from_match(match), parsed, trace
            return self._to_inferred_song(parsed, base_title, normalized_artist), parsed, trace

        return self._to_inferred_song(parsed, base_title, normalized_artist), parsed, None

    def _known_artists(self) -> Iterable[str]:
        try:
            return self._known_artists_provider() or ()
        except Exception:
            logger.exception("Known artist lookup failed; continuing without library artists")
            return ()

    def _from_match(self, match: GateResult) -> ls_module.InferredSong:
        candidate = match.candidate
        return ls_module.InferredSong(
            title=self._normalize_title(clean_candidate_title(candidate.title)),
            artist=self._normalize_artist(candidate.artist),
            source=candidate.provider,
        )

    def _to_inferred_song(
        self, parsed: ParsedTitle, base_title: str, artist_hint: Optional[str]
    ) -> ls_module.InferredSong:
        title = self._normalize_title(parsed.title or base_title)
        artist = self._normalize_artist(parsed.artist)
        if artist and artist != artist_hint:
            return ls_module.InferredSong(title=title, artist=artist, source="regex")
        return ls_module.InferredSong(title=title, artist=artist, source="input")

    @staticmethod
    def _normalize_title(raw_title: str) -> str:
        return " ".join(raw_title.split()).strip()

    @staticmethod
    def _normalize_artist(raw_artist: Optional[str]) -> Optional[str]:
        if raw_artist is None:
            return None
        value = " ".join(raw_artist.split()).strip()
        return value or None
