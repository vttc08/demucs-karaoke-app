"""Lyrics orchestration and cue parsing."""
from __future__ import annotations

import json
import logging
import math
import re
from pathlib import Path
from typing import Any, Optional

from config import settings
from services.lyrics_inference import YouTubeTitleInferrer
from services.lyrics_provider_loader import load_custom_lyrics_providers
from services.lyrics_provider_config import (
    DEFAULT_PRIMARY_PROVIDER,
    ProviderPlan,
    ProviderPlanEntry,
    build_provider_plan,
)
from services.lyrics_providers import (
    LRCLibLyricsProvider,
    MusixmatchLyricsProvider,
    NeteaseLyricsProvider,
    builtin_lyrics_providers,
)
from services.lyrics_resolver import LyricsResolver, provider_health, provider_timeout, score_payload
from services.lyrics_types import (
    InferredSong,
    LyricsPayload,
    LyricsProvider,
    SongMetadataInferrer,
)
from services.ttml_parser import TTMLParseError, is_valid_xml, parse_ttml_to_whisperx_segments

logger = logging.getLogger(__name__)

_TIMESTAMP_PATTERN = re.compile(r"\[(\d{1,3}):(\d{2})(?:\.(\d{1,3}))?\]")
_OFFSET_TAG_PATTERN = re.compile(r"^\[offset:([+-]?\d+)\]\s*$", re.IGNORECASE)
_SYNCED_LYRICS_HINT_RE = re.compile(r"(?m)^\s*\[\d{1,3}:\d{2}(?:\.\d{1,3})?\]")

class LyricsService:
    """Service for lyrics metadata inference, retrieval, and cue parsing."""

    def __init__(
        self,
        metadata_inferrer: Optional[SongMetadataInferrer] = None,
        providers: Optional[list[LyricsProvider]] = None,
    ):
        self.metadata_inferrer = metadata_inferrer or YouTubeTitleInferrer(
            lastfm_api_key=settings.lastfm_api_key
        )
        self._uses_runtime_provider_settings = providers is None
        self._resolver = LyricsResolver(normalize=self._normalize_provider_result)
        if providers is not None:
            self.providers = providers
            return

        self.providers = self._build_default_providers()

    @staticmethod
    def _build_default_providers() -> list[LyricsProvider]:
        default_providers: list[LyricsProvider] = []
        if settings.musixmatch_token.strip():
            default_providers.append(MusixmatchLyricsProvider())
        if settings.lyrics_provider_netease_enabled:
            default_providers.append(NeteaseLyricsProvider())
        if settings.lyrics_provider_lrclib_enabled:
            default_providers.append(LRCLibLyricsProvider())
        return default_providers

    def _get_custom_providers(self) -> list[LyricsProvider]:
        """Load custom providers; the loader re-imports files whose mtime changed."""
        custom_paths = settings.lyrics_provider_custom_paths.strip()
        if not custom_paths:
            return []
        return load_custom_lyrics_providers(custom_paths)

    def build_provider_plan(self) -> ProviderPlan:
        """Providers for the next lookup: runtime settings, or the injected list."""
        if not self._uses_runtime_provider_settings:
            entries = [
                ProviderPlanEntry(
                    provider=provider,
                    name=provider.name,
                    is_custom=False,
                    enabled=True,
                    configured=True,
                )
                for provider in self.providers
            ]
            primary = next((entry for entry in entries if entry.name == DEFAULT_PRIMARY_PROVIDER), None)
            return ProviderPlan(entries=entries, primary=primary)

        plan = build_provider_plan(builtin_lyrics_providers(), self._get_custom_providers())
        self.providers = [entry.provider for entry in plan.entries if entry.active]
        return plan

    def describe_providers(self) -> list[dict[str, object]]:
        """Provider list for the admin UI, in effective order with live status."""
        plan = self.build_provider_plan()
        rows: list[dict[str, object]] = []
        for entry in plan.entries:
            health = provider_health(entry.name)
            rows.append(
                {
                    "name": entry.name,
                    "kind": "custom" if entry.is_custom else "builtin",
                    "enabled": entry.enabled,
                    "configured": entry.configured,
                    "primary": entry is plan.primary,
                    "timeout_seconds": provider_timeout(entry.provider),
                    "cooldown_seconds": round(health.cooldown_remaining(), 1),
                    "last_error": health.last_error_kind,
                }
            )
        return rows

    async def infer_song_metadata(
        self,
        title: str,
        artist: Optional[str] = None,
        channel: Optional[str] = None,
        duration: Optional[int] = None,
    ) -> InferredSong:
        """Infer normalized metadata for downstream lyrics providers.

        ``channel`` (YouTube uploader) and ``duration`` (seconds) are evidence
        only and are passed to the inferrer only when provided, so older
        inferrers keep working.
        """
        kwargs: dict[str, Any] = {}
        if channel:
            kwargs["channel"] = channel
        if duration:
            kwargs["duration"] = int(duration)
        inferred = await self.metadata_inferrer.infer(title=title, artist=artist, **kwargs)
        logger.debug(
            "Inferred lyrics metadata title=%r artist=%r source=%s",
            inferred.title,
            inferred.artist,
            inferred.source,
        )
        return inferred

    async def resolve_lyrics(
        self,
        title: str,
        artist: Optional[str] = None,
        youtube_title: Optional[str] = None,
        infer: Optional[bool] = True,
        channel: Optional[str] = None,
        duration: Optional[int] = None,
    ) -> Optional[LyricsPayload]:
        """Resolve lyrics payload with provider fallback behavior."""
        payload, _inferred = await self.resolve_lyrics_detailed(
            title=title,
            artist=artist,
            youtube_title=youtube_title,
            infer=infer,
            channel=channel,
            duration=duration,
        )
        return payload

    async def resolve_lyrics_detailed(
        self,
        title: str,
        artist: Optional[str] = None,
        youtube_title: Optional[str] = None,
        infer: Optional[bool] = True,
        channel: Optional[str] = None,
        duration: Optional[int] = None,
    ) -> tuple[Optional[LyricsPayload], InferredSong]:
        """Resolve lyrics and also return the metadata used for the lookup.

        Callers reporting "not found" reuse the inferred metadata instead of
        inferring again (which could repeat online lookups).
        """
        lookup_title = (youtube_title or title).strip()
        logger.debug("Got YouTube title=%r artist=%r", lookup_title, artist)
        if infer:
            inferred_song = await self.infer_song_metadata(
                title=lookup_title, artist=artist, channel=channel, duration=duration
            )
        else:
            inferred_song = InferredSong(title=lookup_title, artist=artist, source="input")
        if not inferred_song.title:
            return None, inferred_song
        plan = self.build_provider_plan()
        payload, _trace = await self._resolver.resolve(inferred_song, plan)
        if payload is not None:
            logger.info(
                "Lyrics resolved provider=%s score=%s source=%s title=%r artist=%r synced=%s alternatives=%s",
                payload.provider,
                score_payload(payload),
                inferred_song.source,
                inferred_song.title,
                inferred_song.artist,
                payload.is_synced,
                [alternative.format for alternative in payload.alternatives],
            )
            return payload, inferred_song

        logger.info(
            "Lyrics not found title=%r artist=%r inferred_source=%s",
            inferred_song.title,
            inferred_song.artist,
            inferred_song.source,
        )
        logger.debug("Provider lookup exhausted lyrics not found query=%r", self._build_debug_query(inferred_song))
        return None, inferred_song

    async def fetch_lyrics(
        self,
        title: str,
        artist: Optional[str] = None,
        youtube_title: Optional[str] = None,
        infer: Optional[bool] = True,
    ) -> Optional[str]:
        """
        Fetch lyrics text for a song.

        Args:
            title: Song title
            artist: Artist name (optional)
            youtube_title: Raw YouTube title to infer metadata from (optional)
            infer: Whether to infer song metadata if not provided

        Returns:
            Lyrics text or None if not found
        """
        payload = await self.resolve_lyrics(title=title, artist=artist, youtube_title=youtube_title, infer=infer)
        return payload.lyrics if payload else None

    def parse_lyrics_to_lines(self, lyrics: str) -> list[str]:
        """Parse lyrics text into individual lines."""
        return [line.strip() for line in lyrics.split("\n") if line.strip()]

    @staticmethod
    def _score_payload(payload: LyricsPayload) -> float:
        return score_payload(payload)

    def _normalize_provider_result(
        self,
        provider: LyricsProvider,
        inferred_song: InferredSong,
        result: object,
    ) -> Optional[LyricsPayload]:
        if isinstance(result, LyricsPayload):
            return result
        if isinstance(result, str):
            lyrics_text = result.strip()
            if not lyrics_text:
                return None
            return LyricsPayload(
                lyrics=lyrics_text,
                is_synced=self._looks_like_synced_lyrics(lyrics_text),
                provider=provider.name,
                inferred_song=inferred_song,
            )
        return None

    @staticmethod
    def _looks_like_synced_lyrics(lyrics_text: str) -> bool:
        return bool(_SYNCED_LYRICS_HINT_RE.search(lyrics_text))

    @staticmethod
    def _build_debug_query(inferred_song: InferredSong) -> str:
        if inferred_song.artist:
            return f"{inferred_song.artist} - {inferred_song.title}"
        return inferred_song.title

    def parse_lrc_to_cues(self, lyrics: str) -> list[dict[str, float | str]]:
        """Parse LRC into sorted cue objects."""
        offset_ms = 0
        cues: list[dict[str, float | str]] = []

        for raw_line in lyrics.splitlines():
            line = raw_line.strip()
            if not line:
                continue

            offset_match = _OFFSET_TAG_PATTERN.fullmatch(line)
            if offset_match is not None:
                offset_ms = int(offset_match.group(1))
                continue

            timestamps = list(_TIMESTAMP_PATTERN.finditer(line))
            if not timestamps:
                continue

            text = _TIMESTAMP_PATTERN.sub("", line).strip()
            if not text:
                continue

            for match in timestamps:
                minutes = int(match.group(1))
                seconds = int(match.group(2))
                if seconds >= 60:
                    continue

                fraction_raw = match.group(3)
                fraction = 0.0
                if fraction_raw:
                    fraction = int(fraction_raw) / (10 ** len(fraction_raw))

                total_seconds = minutes * 60 + seconds + fraction + (offset_ms / 1000)
                if total_seconds < 0:
                    continue

                cues.append({"time": total_seconds, "text": text})

        cues.sort(key=lambda cue: float(cue["time"]))
        return cues

    def parse_json_to_cues(self, payload: str) -> list[dict[str, object]]:
        """Parse JSON lyrics cues and normalize their shape."""
        data = json.loads(payload)
        rows: Any = None
        if isinstance(data, dict):
            for key in ("cues", "segments", "items", "lines"):
                if key in data:
                    rows = data.get(key)
                    break
        else:
            rows = data
        if not isinstance(rows, list):
            raise ValueError('JSON lyrics payload must be a list or {"cues": [...]} object')

        cues: list[dict[str, object]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue

            raw_time = row.get("time", row.get("start", row.get("timestamp")))
            if not isinstance(raw_time, (int, float)):
                continue

            timestamp = float(raw_time)
            if not math.isfinite(timestamp):
                continue

            raw_text = row.get("text", row.get("line", row.get("lyric", "")))
            if not isinstance(raw_text, str) or not raw_text.strip():
                words = row.get("words")
                if isinstance(words, list):
                    raw_text = " ".join(
                        str(word.get("word", "")).strip()
                        for word in words
                        if isinstance(word, dict) and str(word.get("word", "")).strip()
                    )
                if not isinstance(raw_text, str) or not raw_text.strip():
                    continue

            text = raw_text.strip()
            if not text:
                continue

            cue: dict[str, object] = {"time": max(0.0, timestamp), "text": text}
            raw_end = row.get("end")
            if isinstance(raw_end, (int, float)):
                end = float(raw_end)
                if math.isfinite(end) and end >= timestamp:
                    cue["end"] = max(0.0, end)
            raw_words = row.get("words")
            if isinstance(raw_words, list):
                words: list[dict[str, object]] = []
                words_are_complete = bool(raw_words)
                for raw_word in raw_words:
                    if not isinstance(raw_word, dict):
                        words_are_complete = False
                        continue

                    word_text = str(raw_word.get("word", "")).strip()
                    raw_start = raw_word.get("start")
                    raw_end = raw_word.get("end")
                    if (
                        not word_text
                        or not isinstance(raw_start, (int, float))
                        or not isinstance(raw_end, (int, float))
                    ):
                        words_are_complete = False
                        continue

                    start = float(raw_start)
                    end = float(raw_end)
                    if not math.isfinite(start) or not math.isfinite(end) or end < start:
                        words_are_complete = False
                        continue

                    words.append({
                        "word": word_text,
                        "start": max(0.0, start),
                        "end": max(0.0, end),
                    })

                if words_are_complete and words:
                    words.sort(key=lambda word: float(word["start"]))
                    cue["words"] = words

            cues.append(cue)

        cues.sort(key=lambda cue: float(cue["time"]))
        return cues

    @staticmethod
    def parse_text_to_lines(payload: str) -> list[str]:
        """Parse plain text lyrics into non-empty display lines."""
        return [line.strip() for line in payload.splitlines() if line.strip()]

    def load_lyrics_payload_from_media_url(self, lyrics_url: str) -> dict[str, object]:
        """Load normalized lyrics payload from a /media or /cache URL."""
        lyrics_file = self._media_url_to_file(lyrics_url)
        if lyrics_file is None:
            raise ValueError("Lyrics path must be a /media or /cache URL")
        if not lyrics_file.exists() or not lyrics_file.is_file():
            raise FileNotFoundError(f"Lyrics file not found: {lyrics_file}")

        suffix = lyrics_file.suffix.lower()
        raw_content = lyrics_file.read_text(encoding="utf-8")

        if suffix == ".json":
            cues = self.parse_json_to_cues(raw_content)
            return {
                "source_format": "json",
                "is_synced": True,
                "cues": cues,
                "lines": [str(cue["text"]) for cue in cues],
            }
        if suffix == ".lrc":
            cues = self.parse_lrc_to_cues(raw_content)
            return {
                "source_format": "lrc",
                "is_synced": True,
                "cues": cues,
                "lines": [str(cue["text"]) for cue in cues],
            }
        if suffix == ".txt":
            lines = self.parse_text_to_lines(raw_content)
            return {
                "source_format": "txt",
                "is_synced": False,
                "cues": [],
                "lines": lines,
            }
        if suffix == ".ttml":
            if not is_valid_xml(raw_content):
                raise ValueError("TTML lyrics must be valid XML")
            try:
                segments = parse_ttml_to_whisperx_segments(raw_content)
            except TTMLParseError as exc:
                raise ValueError(str(exc)) from exc
            cues = [
                {
                    "time": float(segment["start"]),
                    "end": float(segment["end"]),
                    "text": str(segment["text"]),
                    "words": list(segment.get("words") or []),
                }
                for segment in segments
            ]
            return {
                "source_format": "ttml",
                "is_synced": True,
                "cues": cues,
                "lines": [str(cue["text"]) for cue in cues],
            }

        raise ValueError(f"Unsupported lyrics format: {suffix}")

    def load_cues_from_media_url(self, lyrics_url: str) -> tuple[str, list[dict[str, object]]]:
        """Load and parse lyrics cues from a /media or /cache URL."""
        payload = self.load_lyrics_payload_from_media_url(lyrics_url)
        if not payload.get("is_synced"):
            raise ValueError(
                f"Unsupported lyrics format for timed cues: {payload.get('source_format')}"
            )
        return str(payload["source_format"]), list(payload["cues"])

    @staticmethod
    def _media_url_to_file(media_url: str | None) -> Path | None:
        """Map a /media or /cache URL back to local filesystem path."""
        if not media_url:
            return None
        if media_url.startswith("/media/"):
            return LyricsService._resolve_safe_sidecar_path(
                settings.media_path, media_url.removeprefix("/media/")
            )
        if media_url.startswith("/cache/"):
            return LyricsService._resolve_safe_sidecar_path(
                settings.cache_path, media_url.removeprefix("/cache/")
            )
        return None

    @staticmethod
    def _resolve_safe_sidecar_path(base_dir: Path, relative_path: str) -> Path:
        """Resolve sidecar path under media/cache roots only."""
        candidate = (base_dir / relative_path).resolve()
        base_resolved = base_dir.resolve()
        if not str(candidate).startswith(str(base_resolved)):
            raise ValueError("Lyrics path points outside configured storage roots")
        return candidate


__all__ = [
    "InferredSong",
    "LyricsPayload",
    "SongMetadataInferrer",
    "LyricsProvider",
    "YouTubeTitleInferrer",
    "LRCLibLyricsProvider",
    "MusixmatchLyricsProvider",
    "NeteaseLyricsProvider",
    "LyricsService",
]
