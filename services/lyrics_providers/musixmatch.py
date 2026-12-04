"""Musixmatch lyrics provider (mobile macro API)."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import difflib
import unicodedata
from typing import Any, Optional

from config import settings
from services import lyrics_types as ls_module
from services.rate_limit import describe_http_error
from services.ttml_parser import (
    TTMLParseError,
    has_word_level_timing,
    is_valid_xml,
    parse_ttml_to_whisperx_segments,
)

logger = logging.getLogger(__name__)

_MUSIXMATCH_BASE_URL = "https://apic-appmobile.musixmatch.com/ws/1.1/macro.subtitles.get"
_MUSIXMATCH_PARAMS = {
    "format": "json",
    "namespace": "lyrics_richsynched",
    "subtitle_format": "mxm",
    "app_id": "mac-ios-v2.0",
    "optional_calls": "track.richsync",
}
_MUSIXMATCH_DISCLAIMER_RE = re.compile(r"not\s+for\s+commercial\s+use", re.IGNORECASE)
_ISRC_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}\d{7}$", re.IGNORECASE)


class MusixmatchLyricsProvider:
    """Musixmatch-backed lyrics fetch provider."""

    name = "musixmatch"
    _cached_mobile_token: Optional[str] = None
    _cached_mobile_token_source: Optional[str] = None

    def __init__(self, token: Optional[str] = None, base_url: Optional[str] = None):
        self.token = (token if token is not None else settings.musixmatch_token).strip()
        self.base_url = (base_url or _MUSIXMATCH_BASE_URL).rstrip("/")
        self.token_url = f"{self.base_url.rsplit('/', 1)[0]}/token.get"
        self.headers = {
            "Host": "apic-appmobile.musixmatch.com",
            "authority": "apic-appmobile.musixmatch.com",
            "X-Cookie": "x-mxm-token-guid=",
            "x-mxm-app-version": "10.1.1",
            "X-User-Agent": "Musixmatch/2025120901 CFNetwork/3860.300.31 Darwin/25.2.0",
            "Accept-Language": "en-US,en;q=0.9",
            "Connection": "keep-alive",
            "Accept": "application/json",
        }

    async def fetch(self, inferred_song: ls_module.InferredSong, **kwargs: Any) -> Optional[ls_module.LyricsPayload]:
        if not self.token or not inferred_song.title.strip():
            return None

        try:
            async with ls_module.httpx.AsyncClient(
                **ls_module.build_httpx_client_kwargs(timeout=10.0)
            ) as client:
                token = self._active_token()
                payload = await self._request_macro(client, inferred_song, token)
                if self._extract_api_status(payload) == 401:
                    self._invalidate_cached_token()
                    token = await self._request_mobile_token(client)
                    if not token:
                        return None
                    self._cache_mobile_token(token)
                    payload = await self._request_macro(client, inferred_song, token)
        except ls_module.httpx.HTTPError as exc:
            logger.warning(
                "Musixmatch request failed title=%r artist=%r error=%s",
                inferred_song.title,
                inferred_song.artist,
                describe_http_error(exc),
            )
            return None
        except ValueError as exc:
            logger.warning(
                "Musixmatch response decode failed title=%r artist=%r error=%s",
                inferred_song.title,
                inferred_song.artist,
                exc,
            )
            return None

        macro_calls = self._extract_macro_calls(payload)
        if macro_calls is None:
            return None

        resolved_song = self._resolve_song(inferred_song, macro_calls)
        is_match, title_similarity, artist_similarity = self._match_confidence(
            inferred_song,
            resolved_song,
        )
        if not is_match:
            logger.warning(
                "Musixmatch result rejected: metadata mismatch requested_title=%r "
                "requested_artist=%r returned_title=%r returned_artist=%r "
                "title_similarity=%.2f artist_similarity=%.2f",
                inferred_song.title,
                inferred_song.artist,
                resolved_song.title,
                resolved_song.artist,
                title_similarity,
                artist_similarity,
            )
            return None

        synced = self._extract_synced_lrc(macro_calls)
        if synced:
            alternatives: tuple[ls_module.LyricsAlternative, ...] = ()
            isrc = self._extract_isrc(macro_calls)
            if isrc:
                ttml = await self._fetch_ttml(isrc)
                if ttml:
                    alternatives = (
                        ls_module.LyricsAlternative(
                            lyrics=ttml,
                            format="ttml",
                            provider="lyrics-storage",
                            is_synced=True,
                        ),
                    )
            return ls_module.LyricsPayload(
                lyrics=synced,
                is_synced=True,
                provider=self.name,
                inferred_song=resolved_song,
                provider_score=120.0,
                alternatives=alternatives,
            )

        plain = self._extract_plain_lyrics(macro_calls)
        if plain:
            return ls_module.LyricsPayload(
                lyrics=plain,
                is_synced=False,
                provider=self.name,
                inferred_song=resolved_song,
                provider_score=90.0,
            )

        if self._is_instrumental(macro_calls):
            return ls_module.LyricsPayload(
                lyrics="[00:00.00]♪ Instrumental ♪",
                is_synced=True,
                provider=self.name,
                inferred_song=resolved_song,
                provider_score=70.0,
            )
        return None

    def _active_token(self) -> str:
        provider_type = type(self)
        if (
            provider_type._cached_mobile_token
            and provider_type._cached_mobile_token_source == self.token
        ):
            return provider_type._cached_mobile_token
        return self.token

    def _cache_mobile_token(self, token: str) -> None:
        provider_type = type(self)
        provider_type._cached_mobile_token = token
        provider_type._cached_mobile_token_source = self.token

    def _invalidate_cached_token(self) -> None:
        provider_type = type(self)
        if provider_type._cached_mobile_token_source == self.token:
            provider_type._cached_mobile_token = None
            provider_type._cached_mobile_token_source = None

    async def _request_macro(
        self,
        client: ls_module.httpx.AsyncClient,
        inferred_song: ls_module.InferredSong,
        token: str,
    ) -> object:
        params = {
            **_MUSIXMATCH_PARAMS,
            "q_track": inferred_song.title,
            "q_artist": inferred_song.artist or "",
            "q_artists": inferred_song.artist or "",
            "usertoken": token,
            "t": str(int(time.time() * 1000)),
        }
        response = await client.get(self.base_url, params=params, headers=self.headers)
        response.raise_for_status()
        return response.json()

    async def _request_mobile_token(
        self,
        client: ls_module.httpx.AsyncClient,
    ) -> Optional[str]:
        response = await client.get(
            self.token_url,
            params={
                "app_id": _MUSIXMATCH_PARAMS["app_id"],
                "user_language": "en",
                "t": str(int(time.time() * 1000)),
            },
            headers=self.headers,
        )
        response.raise_for_status()
        payload = response.json()
        if self._extract_api_status(payload) != 200:
            logger.warning(
                "Musixmatch mobile token refresh rejected status=%s",
                self._extract_api_status(payload),
            )
            return None

        message = payload.get("message") if isinstance(payload, dict) else None
        body = message.get("body") if isinstance(message, dict) else None
        token = str(body.get("user_token") or "").strip() if isinstance(body, dict) else ""
        if not token:
            logger.warning("Musixmatch mobile token refresh returned no token")
            return None
        logger.info("Musixmatch mobile token refreshed")
        return token

    @staticmethod
    def _extract_api_status(payload: object) -> object:
        if not isinstance(payload, dict):
            return None
        message = payload.get("message")
        if not isinstance(message, dict):
            return None
        header = message.get("header")
        return header.get("status_code") if isinstance(header, dict) else None

    @staticmethod
    def _extract_macro_calls(payload: object) -> Optional[dict]:
        if not isinstance(payload, dict):
            return None

        message = payload.get("message")
        if not isinstance(message, dict):
            return None

        header = message.get("header")
        if isinstance(header, dict):
            status_code = header.get("status_code")
            hint = str(header.get("hint", "")).lower()
            if status_code != 200 and hint == "renew":
                logger.warning("Musixmatch token rejected: renew required")
                return None

        body = message.get("body")
        if not isinstance(body, dict):
            return None

        macro_calls = body.get("macro_calls")
        if not isinstance(macro_calls, dict):
            return None

        matcher_header = (
            macro_calls.get("matcher.track.get", {})
            .get("message", {})
            .get("header", {})
        )
        if not isinstance(matcher_header, dict):
            return None

        matcher_status = matcher_header.get("status_code")
        if matcher_status != 200:
            if matcher_status == 404:
                logger.info("Musixmatch song not found")
            elif matcher_status == 401:
                logger.warning("Musixmatch token timed out or unauthorized")
            else:
                logger.warning("Musixmatch matcher error status=%s", matcher_status)
            return None
        return macro_calls

    @staticmethod
    def _resolve_song(inferred_song: ls_module.InferredSong, macro_calls: dict) -> ls_module.InferredSong:
        track = (
            macro_calls.get("matcher.track.get", {})
            .get("message", {})
            .get("body", {})
            .get("track", {})
        )
        if not isinstance(track, dict):
            return inferred_song

        track_name = str(track.get("track_name", "")).strip() or inferred_song.title
        artist_name = str(track.get("artist_name", "")).strip() or inferred_song.artist
        return ls_module.InferredSong(title=track_name, artist=artist_name, source=inferred_song.source)

    @staticmethod
    def _match_confidence(
        requested_song: ls_module.InferredSong,
        returned_song: ls_module.InferredSong,
    ) -> tuple[bool, float, float]:
        """Check that Musixmatch matched the song that was actually requested."""
        requested_title = MusixmatchLyricsProvider._normalize_match_text(requested_song.title)
        returned_title = MusixmatchLyricsProvider._normalize_match_text(returned_song.title)
        title_similarity = MusixmatchLyricsProvider._similarity(
            requested_title,
            returned_title,
        )
        title_matches = MusixmatchLyricsProvider._texts_match(
            requested_title,
            returned_title,
            minimum_similarity=0.70,
        )

        requested_artist = MusixmatchLyricsProvider._normalize_match_text(
            requested_song.artist or ""
        )
        returned_artist = MusixmatchLyricsProvider._normalize_match_text(
            returned_song.artist or ""
        )
        if not requested_artist:
            return title_matches, title_similarity, 1.0

        artist_similarity = MusixmatchLyricsProvider._similarity(
            requested_artist,
            returned_artist,
        )
        artist_matches = MusixmatchLyricsProvider._texts_match(
            requested_artist,
            returned_artist,
            minimum_similarity=0.60,
        )
        if title_similarity >= 0.90:
            # Exact or near-exact titles are safe when Musixmatch canonicalizes
            # an artist alias or transliteration differently from our metadata.
            return True, title_similarity, artist_similarity
        return title_matches and artist_matches, title_similarity, artist_similarity

    @staticmethod
    def _normalize_match_text(value: str) -> str:
        normalized = unicodedata.normalize("NFKC", value).casefold()
        normalized = re.sub(r"[^\w\s]", " ", normalized)
        return " ".join(normalized.split())

    @staticmethod
    def _similarity(left: str, right: str) -> float:
        if not left or not right:
            return 0.0
        return difflib.SequenceMatcher(None, left, right).ratio()

    @staticmethod
    def _texts_match(left: str, right: str, *, minimum_similarity: float) -> bool:
        if not left or not right:
            return False
        if left == right or f" {left} " in f" {right} " or f" {right} " in f" {left} ":
            return True
        return MusixmatchLyricsProvider._similarity(left, right) >= minimum_similarity

    @staticmethod
    def _extract_synced_lrc(macro_calls: dict) -> Optional[str]:
        subtitle_body = MusixmatchLyricsProvider._extract_macro_body(
            macro_calls, "track.subtitles.get", "tracks.subtitles.get"
        )
        if not isinstance(subtitle_body, dict):
            return None

        subtitle_list = subtitle_body.get("subtitle_list")
        if not isinstance(subtitle_list, list) or not subtitle_list:
            return None

        subtitle = subtitle_list[0]
        if not isinstance(subtitle, dict):
            return None

        subtitle_data = subtitle.get("subtitle")
        if not isinstance(subtitle_data, dict):
            return None

        subtitle_payload = subtitle_data.get("subtitle_body")
        if not isinstance(subtitle_payload, str) or not subtitle_payload.strip():
            return None

        try:
            rows = json.loads(subtitle_payload)
        except ValueError:
            logger.warning("Musixmatch subtitle payload is not valid JSON")
            return None
        if not isinstance(rows, list):
            return None

        lines: list[str] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            time_obj = row.get("time")
            if not isinstance(time_obj, dict):
                continue

            minutes = MusixmatchLyricsProvider._coerce_int(time_obj.get("minutes"), default=-1)
            seconds = MusixmatchLyricsProvider._coerce_int(time_obj.get("seconds"), default=-1)
            hundredths = MusixmatchLyricsProvider._coerce_int(
                time_obj.get("hundredths"), default=0
            )
            if minutes < 0 or not 0 <= seconds < 60:
                continue
            hundredths = max(0, min(99, hundredths))

            text = str(row.get("text") or "♪").strip()
            lines.append(f"[{minutes:02d}:{seconds:02d}.{hundredths:02d}]{text}")

        if not lines:
            return None
        return "\n".join(lines)

    @staticmethod
    def _extract_macro_body(macro_calls: dict, *names: str) -> dict:
        for name in names:
            call = macro_calls.get(name)
            if not isinstance(call, dict):
                continue
            message = call.get("message")
            body = message.get("body") if isinstance(message, dict) else None
            if isinstance(body, dict):
                return body
        return {}

    @staticmethod
    def _extract_isrc(macro_calls: dict) -> Optional[str]:
        """Extract the first usable ISRC from the matcher macro response."""
        body = MusixmatchLyricsProvider._extract_macro_body(macro_calls, "matcher.track.get")
        track = body.get("track")
        if not isinstance(track, dict):
            return None

        candidates: list[object] = []
        commontrack_isrcs = track.get("commontrack_isrcs")
        if isinstance(commontrack_isrcs, list):
            candidates.extend(commontrack_isrcs)
        candidates.append(track.get("track_isrc"))

        def flatten(values: list[object]):
            for value in values:
                if isinstance(value, list):
                    yield from flatten(value)
                else:
                    yield value

        for candidate in flatten(candidates):
            normalized = str(candidate or "").strip().upper()
            if _ISRC_RE.fullmatch(normalized):
                return normalized
        return None

    async def _fetch_ttml(self, isrc: str) -> Optional[str]:
        base_url = settings.lyrics_ttml_storage_url.strip().rstrip("/")
        if not base_url:
            return None

        try:
            timeout_seconds = max(0.1, float(settings.lyrics_ttml_upgrade_timeout_seconds))
        except (TypeError, ValueError):
            timeout_seconds = 3.0

        url = f"{base_url}/{isrc}.ttml"
        timeout = ls_module.httpx.Timeout(
            timeout_seconds,
            connect=min(timeout_seconds, 1.5),
            read=timeout_seconds,
            write=min(timeout_seconds, 1.5),
            pool=min(timeout_seconds, 1.5),
        )
        client_kwargs = ls_module.build_httpx_client_kwargs(timeout_seconds)
        client_kwargs["timeout"] = timeout
        try:
            async with asyncio.timeout(timeout_seconds):
                async with ls_module.httpx.AsyncClient(**client_kwargs) as client:
                    response = await client.get(url)
                    response.raise_for_status()
                    content = response.text.strip()
        except (asyncio.TimeoutError, ls_module.httpx.HTTPError) as exc:
            logger.info("TTML upgrade unavailable isrc=%s error=%s", isrc, exc)
            return None

        if not is_valid_xml(content):
            logger.info("TTML upgrade returned invalid XML isrc=%s", isrc)
            return None
        try:
            if not parse_ttml_to_whisperx_segments(content):
                logger.info("TTML upgrade returned no timed cues isrc=%s", isrc)
                return None
        except TTMLParseError as exc:
            logger.info("TTML upgrade parse failed isrc=%s error=%s", isrc, exc)
            return None
        if not has_word_level_timing(content):
            logger.info("TTML upgrade has no word-level timing isrc=%s", isrc)
            return None
        return content

    @staticmethod
    def _extract_plain_lyrics(macro_calls: dict) -> Optional[str]:
        lyrics_body = (
            macro_calls.get("track.lyrics.get", {})
            .get("message", {})
            .get("body", {})
        )
        if not isinstance(lyrics_body, dict):
            return None

        lyrics_data = lyrics_body.get("lyrics")
        if not isinstance(lyrics_data, dict):
            return None
        if bool(lyrics_data.get("restricted")):
            logger.info("Musixmatch lyrics are restricted")
            return None

        plain = lyrics_data.get("lyrics_body")
        if not isinstance(plain, str) or not plain.strip():
            return None

        cleaned_lines = []
        for line in plain.splitlines():
            stripped = line.strip()
            if not stripped:
                cleaned_lines.append("")
                continue
            if _MUSIXMATCH_DISCLAIMER_RE.search(stripped):
                continue
            if set(stripped) == {"*"}:
                continue
            cleaned_lines.append(stripped)
        cleaned = "\n".join(cleaned_lines).strip()
        return cleaned or None

    @staticmethod
    def _is_instrumental(macro_calls: dict) -> bool:
        track = (
            macro_calls.get("matcher.track.get", {})
            .get("message", {})
            .get("body", {})
            .get("track", {})
        )
        if not isinstance(track, dict):
            return False
        return bool(track.get("instrumental"))

    @staticmethod
    def _coerce_int(value: object, default: int = 0) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default
