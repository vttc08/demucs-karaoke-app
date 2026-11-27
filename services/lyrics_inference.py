"""Lyrics metadata inference utilities."""
from __future__ import annotations

import logging
import re
from typing import Callable, Iterable, Optional

from services import lyrics_types as ls_module
from services.title_parser import HIGH, MEDIUM, ParsedTitle, parse_title

logger = logging.getLogger(__name__)

_LASTFM_QUERY_NOISE = re.compile(
    r"\b(?:official|lyrics?|karaoke|video|audio|full\s+video|live|hd|4k|8k|version|theme)\b",
    re.IGNORECASE,
)


def _default_known_artists() -> Iterable[str]:
    from services.known_artists import known_artists

    return known_artists.get()


class YouTubeTitleInferrer:
    """Infer artist/title from noisy YouTube-style titles.

    The local parser (``services.title_parser``) runs first. Last.fm is only
    consulted, when a key is configured, for low-confidence parses.
    """

    def __init__(
        self,
        lastfm_api_key: str | None = None,
        known_artists_provider: Callable[[], Iterable[str]] = _default_known_artists,
    ):
        self.lastfm_api_key = (lastfm_api_key or "").strip()
        self._known_artists_provider = known_artists_provider

    async def infer(
        self,
        title: str,
        artist: Optional[str] = None,
        channel: Optional[str] = None,
    ) -> ls_module.InferredSong:
        base_title = title.strip()
        normalized_artist = self._normalize_artist(artist)
        if not base_title:
            return ls_module.InferredSong(title="", artist=normalized_artist, source="input")

        parsed = parse_title(
            base_title,
            channel=channel,
            artist_hint=normalized_artist,
            known_artists=self._known_artists(),
        )
        logger.debug(
            "Parsed title metadata confidence=%s reasons=%s input_length=%s has_channel=%s",
            parsed.confidence,
            ",".join(parsed.reasons),
            len(base_title),
            bool(channel),
        )

        if self.lastfm_api_key and parsed.confidence not in (HIGH, MEDIUM):
            lastfm_match = await self._lookup_lastfm(self._lastfm_query(parsed, base_title))
            if lastfm_match is not None:
                return lastfm_match

        return self._to_inferred_song(parsed, base_title, normalized_artist)

    def _known_artists(self) -> Iterable[str]:
        try:
            return self._known_artists_provider() or ()
        except Exception:
            logger.exception("Known artist lookup failed; continuing without library artists")
            return ()

    @staticmethod
    def _lastfm_query(parsed: ParsedTitle, base_title: str) -> str:
        if parsed.title and parsed.artist:
            return f"{parsed.artist} - {parsed.title}"
        return parsed.title or base_title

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

    @staticmethod
    def _clean_search_query(song_name: str) -> str:
        cleaned = re.sub(r"\([^)]*\)", " ", song_name)
        cleaned = re.sub(r"\[[^\]]*\]", " ", cleaned)
        cleaned = _LASTFM_QUERY_NOISE.sub(" ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" -|")
        return cleaned or song_name

    @staticmethod
    def _split_query_parts(query: str) -> tuple[str, str]:
        parts = re.split(r"\s+[-|]\s+", query.lower())
        if len(parts) < 2:
            parts = re.split(r"\s*[-|]\s*", query.lower())
        if len(parts) >= 2:
            return parts[0].strip(), parts[1].strip()
        return query.lower().strip(), ""

    @staticmethod
    def _normalize_for_comparison(text: str) -> str:
        normalized = text.lower().replace("&", " and ")
        normalized = normalized.replace("'", "").replace("\u2019", "")
        normalized = re.sub(r"[^\w\s]", " ", normalized)
        normalized = re.sub(r"\s+", " ", normalized)
        return normalized.strip()

    @staticmethod
    def _strip_artist_from_track(track_name: str, artist_name: str) -> str:
        track_normalized = YouTubeTitleInferrer._normalize_for_comparison(track_name)
        artist_normalized = YouTubeTitleInferrer._normalize_for_comparison(artist_name)

        if track_normalized.startswith(artist_normalized + " "):
            match = re.match(r"^.{0,50}?(?:\s*[-\u2013\u2014|:]\s*|\s+/\s+)(.+)$", track_name)
            if match:
                before_separator = track_name[: match.start(1)].strip()
                before_separator = re.sub(r"\s*[-\u2013\u2014|:/]\s*$", "", before_separator)
                if YouTubeTitleInferrer._normalize_for_comparison(before_separator) == artist_normalized:
                    return match.group(1)

        return track_name

    @staticmethod
    def _score_lastfm_result(result: dict, original_query: str) -> int:
        track_name = str(result.get("name", "")).strip().lower()
        artist_name = str(result.get("artist", "")).strip().lower()
        if not track_name or not artist_name:
            return -1000

        part1, part2 = YouTubeTitleInferrer._split_query_parts(original_query)
        part1_normalized = YouTubeTitleInferrer._normalize_for_comparison(part1)
        part2_normalized = YouTubeTitleInferrer._normalize_for_comparison(part2)
        track_normalized = YouTubeTitleInferrer._normalize_for_comparison(track_name)
        artist_normalized = YouTubeTitleInferrer._normalize_for_comparison(artist_name)

        score = 0

        if part2_normalized:
            if part1_normalized == track_normalized and part2_normalized == artist_normalized:
                score += 100
            elif part2_normalized == track_normalized and part1_normalized == artist_normalized:
                score += 100
            elif part1_normalized and part1_normalized in track_normalized:
                score += 50
            elif part2_normalized and part2_normalized in track_normalized:
                score += 50
        else:
            if part1_normalized == track_normalized:
                score += 100
            elif part1_normalized in track_normalized:
                score += 50

        if artist_normalized not in part1_normalized and artist_normalized not in part2_normalized:
            score -= 100
        if artist_normalized in track_normalized:
            score -= 50
        if " - " in track_name or any(token in track_name for token in ("live", "version", "remix")):
            score -= 30
        if len(track_name) > 60:
            score -= 20
        if str(result.get("name", "")).isupper() or str(result.get("artist", "")).isupper():
            score -= 10
        if result.get("mbid"):
            score += 5
        return score

    async def _lookup_lastfm(self, query: str) -> Optional[ls_module.InferredSong]:
        cleaned_query = self._clean_search_query(query)
        params = {
            "method": "track.search",
            "track": cleaned_query,
            "api_key": self.lastfm_api_key,
            "format": "json",
            "limit": 10,
        }
        try:
            async with ls_module.httpx.AsyncClient(
                **ls_module.build_httpx_client_kwargs(timeout=5.0)
            ) as client:
                response = await client.get("https://ws.audioscrobbler.com/2.0/", params=params)
                response.raise_for_status()
                payload = response.json()
        except ls_module.httpx.HTTPError as exc:
            logger.warning("LastFM lookup failed query=%r error=%s", query, exc)
            return None

        if not isinstance(payload, dict):
            return None

        tracks = payload.get("results", {}).get("trackmatches", {}).get("track", [])
        if isinstance(tracks, dict):
            tracks = [tracks]
        if not isinstance(tracks, list) or not tracks:
            return None

        candidates = [row for row in tracks if isinstance(row, dict)]
        if not candidates:
            return None
        best = max(candidates, key=lambda row: self._score_lastfm_result(row, cleaned_query))
        track_name = str(best.get("name", "")).strip()
        artist_name = str(best.get("artist", "")).strip()
        if not track_name:
            return None
        clean_track_name = self._strip_artist_from_track(track_name, artist_name)
        return ls_module.InferredSong(
            title=self._normalize_title(clean_track_name),
            artist=self._normalize_artist(artist_name),
            source="lastfm",
        )
