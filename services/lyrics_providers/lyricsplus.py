"""LyricsPlus (KPoe) JSON: timed rows with optional absolute syllable tokens.

``GET {base}/v2/lyrics/get?title=..&artist=..[&duration=<s>]`` returns
``{"type": "Word"|"Line"|..., "metadata": {...}, "lyrics": [row, ...]}``.
Each row has absolute ``time`` and ``duration`` in milliseconds, ``text``,
and for word sync ``syllabus[]`` tokens with their own absolute times.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Optional

import httpx

from config import settings
from services.chinese_lyrics_service import ChineseLyricsService
from services.lyrics_types import CLIENT_USER_AGENT, InferredSong, LyricsPayload, build_httpx_client_kwargs
from services.lyricsfile_builder import TimedLine, TimedWord, clean_lines, lines_to_lrc, word_alternative

_chinese = ChineseLyricsService()


class LyricsPlusProvider:
    name = "lyricsplus"
    timeout_seconds = 10.0

    async def fetch(self, inferred_song: InferredSong, **kwargs) -> Optional[LyricsPayload]:
        if not inferred_song.title.strip() or not inferred_song.artist:
            return None
        url = settings.lyricsplus_api_url.rstrip("/") + "/v2/lyrics/get"
        params = {"title": inferred_song.title, "artist": inferred_song.artist}
        async with httpx.AsyncClient(
            headers={"User-Agent": CLIENT_USER_AGENT}, **build_httpx_client_kwargs(8)
        ) as client:
            response = None
            if inferred_song.duration:
                response = await client.get(url, params={**params, "duration": inferred_song.duration})
                if response.status_code == 404:
                    response = None  # Music videos outlast the recording; retry by metadata.
            if response is None:
                response = await client.get(url, params=params)
        if response.status_code == 404:
            return None
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or not isinstance(data.get("lyrics"), list):
            return None
        if not _metadata_matches(data.get("metadata"), inferred_song):
            return None

        lines = parse_rows(data["lyrics"])
        if inferred_song.duration and lines and lines[-1].start_ms > (inferred_song.duration + 4) * 1000:
            return None  # Longer recording (extended/live) than the media.
        lrc = lines_to_lrc(lines)
        if not lrc:
            return None
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        alternative = None
        if str(data.get("type") or "").casefold() in {"word", "syllable"}:
            alternative = word_alternative(
                lines, provider=self.name, title=inferred_song.title, artist=inferred_song.artist
            )
        return LyricsPayload(
            lyrics=lrc,
            is_synced=True,
            provider=self.name,
            inferred_song=inferred_song,
            provider_score=120.0,
            provider_details={"upstream_source": metadata.get("source")},
            alternatives=(alternative,) if alternative else (),
        )


def parse_rows(rows: list) -> list[TimedLine]:
    lines = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        start, duration = _ms(row.get("time")), _ms(row.get("duration"))
        if start is None:
            continue
        end = start + duration if duration is not None else None
        words = []
        for token in row.get("syllabus") or []:
            if not isinstance(token, dict) or token.get("isBackground"):
                continue
            at, length = _ms(token.get("time")), _ms(token.get("duration"))
            if at is not None:
                words.append(TimedWord(str(token.get("text") or ""), at, at + length if length is not None else None))
        if not words:
            words = [TimedWord(str(row.get("text") or ""), start, end)]
        lines.append(TimedLine(start, tuple(words), end))
    return clean_lines(lines)


def _ms(value: object) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return None
    return int(value)


def _normalize(value: str) -> str:
    value = _chinese.simplify_text(unicodedata.normalize("NFKC", value or "")).casefold()
    return "".join(re.findall(r"\w+", value))


def _metadata_matches(metadata: object, song: InferredSong) -> bool:
    """Reject a reported recording whose title clearly differs; absent metadata is trusted."""
    if not isinstance(metadata, dict):
        return True
    title = _normalize(str(metadata.get("title") or ""))
    if not title:
        return True
    wanted = _normalize(song.title)
    return title == wanted or difflib.SequenceMatcher(None, title, wanted).ratio() >= 0.8 or wanted in title
