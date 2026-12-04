"""LRCLIB lyrics provider (search through the shared LRCLIB client)."""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

from config import settings
from services import lyrics_types as ls_module
from services.lrclib_client import LrclibClient, lrclib_client
from services.lyrics_providers.netease import _NETEASE_CJK_RE
from services.lyricsfile_parser import has_word_level_timing as lyricsfile_has_word_timing
from services.rate_limit import ProviderError

logger = logging.getLogger(__name__)

# Exact title + exact artist: further LRCLIB queries cannot do better.
_LRCLIB_EARLY_STOP_SCORE = 140
_LRCLIB_LYRICS_TOKEN_WAIT_SECONDS = 2.0


class LRCLibLyricsProvider:
    """LRCLib-backed lyrics fetch provider."""

    name = "lrclib"
    # Resolver budget: up to three searches, each waiting up to 2s for a rate-limit token.
    timeout_seconds = 30.0

    def __init__(self, base_url: Optional[str] = None, client: Optional[LrclibClient] = None):
        self.base_url = (base_url or settings.lrclib_api_url).rstrip("/")
        self.client = client or lrclib_client

    async def fetch(self, inferred_song: ls_module.InferredSong, **kwargs: Any) -> Optional[ls_module.LyricsPayload]:
        queries = self._build_queries(inferred_song)
        best_entry: dict | None = None
        best_score: float | None = None

        for query in queries:
            try:
                rows = await self.client.search(
                    query, base_url=self.base_url, wait_seconds=_LRCLIB_LYRICS_TOKEN_WAIT_SECONDS
                )
            except ProviderError as exc:
                # Cooldown, rate limit or HTTP failure: keep what earlier queries found.
                logger.warning(
                    "LRCLib search failed title=%r artist=%r kind=%s status=%s",
                    inferred_song.title,
                    inferred_song.artist,
                    exc.kind,
                    exc.status,
                )
                break
            for row in rows:
                if not self._has_lyrics(row) or not self._title_related(row, inferred_song):
                    continue
                if not self._artist_compatible(row, inferred_song):
                    continue
                score = self._score_entry(row, inferred_song)
                if best_score is None or score > best_score:
                    best_score = score
                    best_entry = row
            if best_score is not None and best_score >= _LRCLIB_EARLY_STOP_SCORE:
                break

        if not best_entry:
            return None

        details = {
            "lrclib_id": best_entry.get("id"),
            "matched_title": str(best_entry.get("trackName") or best_entry.get("name") or ""),
            "matched_artist": str(best_entry.get("artistName") or ""),
        }
        synced = best_entry.get("syncedLyrics")
        if isinstance(synced, str) and synced.strip():
            return ls_module.LyricsPayload(
                lyrics=synced,
                is_synced=True,
                provider=self.name,
                inferred_song=inferred_song,
                provider_score=best_score,
                provider_details=details,
                alternatives=self._lyricsfile_alternatives(best_entry),
            )

        plain = best_entry.get("plainLyrics")
        if isinstance(plain, str) and plain.strip():
            return ls_module.LyricsPayload(
                lyrics=plain,
                is_synced=False,
                provider=self.name,
                inferred_song=inferred_song,
                provider_score=best_score,
                provider_details=details,
            )

        return None

    def _lyricsfile_alternatives(self, entry: dict) -> tuple[ls_module.LyricsAlternative, ...]:
        """Offer LRCLIB's word-synced Lyricsfile (YAML) as an upgrade.

        Search rows already carry ``lyricsfile``; ``hasWordSync`` marks the ones
        with ``lines[].words``. No extra request is made.
        """
        lyricsfile = entry.get("lyricsfile")
        if not entry.get("hasWordSync") or not isinstance(lyricsfile, str) or not lyricsfile.strip():
            return ()
        if not lyricsfile_has_word_timing(lyricsfile):
            logger.info("LRCLib lyricsfile has no usable word timing lrclib_id=%s", entry.get("id"))
            return ()
        return (
            ls_module.LyricsAlternative(
                lyrics=lyricsfile.strip(),
                format="lyricsfile",
                provider=self.name,
                is_synced=True,
            ),
        )

    @staticmethod
    def _build_queries(inferred_song: ls_module.InferredSong) -> list[str]:
        queries = [inferred_song.title]
        if inferred_song.artist:
            # "artist title" first: it is the metadata resolver's query, so it is often cached.
            queries.insert(0, f"{inferred_song.artist} {inferred_song.title}")
            queries.append(f"{inferred_song.title} {inferred_song.artist}")
        return [query for query in queries if query.strip()]

    @staticmethod
    def _has_lyrics(entry: dict) -> bool:
        return any(
            isinstance(entry.get(key), str) and entry[key].strip() for key in ("syncedLyrics", "plainLyrics")
        )

    @staticmethod
    def _artist_compatible(entry: dict, inferred_song: ls_module.InferredSong) -> bool:
        """With a requested artist, reject entries credited to a different artist.

        Names in different scripts (周杰倫 vs Jay Chou) cannot be compared, so
        they are allowed; same-script names must share a folded artist part.
        """
        from services.title_parser import fold_key

        wanted = inferred_song.artist or ""
        got = str(entry.get("artistName") or "")
        if not wanted.strip() or not got.strip():
            return True
        if bool(_NETEASE_CJK_RE.search(wanted)) != bool(_NETEASE_CJK_RE.search(got)):
            return True
        split = re.compile(r"\s*(?:,|&|/|、|\band\b|\bx\b|\bfeat\.?|\bft\.?)\s*", re.IGNORECASE)
        wanted_parts = {fold_key(part) for part in split.split(wanted)} - {""}
        got_key = fold_key(got)
        return any(part in got_key or got_key in part for part in wanted_parts)

    @staticmethod
    def _title_related(entry: dict, inferred_song: ls_module.InferredSong) -> bool:
        """Reject entries whose title shares nothing with the requested title.

        Without this the best of an unrelated result set was returned (e.g. a
        different song by an artist that matched the query keywords).
        """
        from services.title_parser import fold_key

        wanted = fold_key(inferred_song.title)
        got = fold_key(str(entry.get("trackName") or entry.get("name") or ""))
        if not wanted or not got:
            return False
        return wanted in got or got in wanted

    @staticmethod
    def _score_entry(entry: dict, inferred_song: ls_module.InferredSong) -> int:
        normalized_title = inferred_song.title.lower().strip()
        normalized_artist = (inferred_song.artist or "").lower().strip()
        entry_title = str(entry.get("trackName", "")).lower().strip()
        entry_artist = str(entry.get("artistName", "")).lower().strip()

        score = 0
        if normalized_title and entry_title == normalized_title:
            score += 100
        elif normalized_title and normalized_title in entry_title:
            score += 60
        if normalized_artist and entry_artist == normalized_artist:
            score += 40
        elif normalized_artist and normalized_artist in entry_artist:
            score += 20
        if isinstance(entry.get("syncedLyrics"), str) and entry["syncedLyrics"].strip():
            score += 10
        if isinstance(entry.get("plainLyrics"), str) and entry["plainLyrics"].strip():
            score += 2
        return score
