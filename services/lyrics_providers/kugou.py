"""KuGou lyrics: metadata search, then encrypted KRC with per-character timing.

Wire shape (public ``lyrics.kugou.com`` API, no account needed):

1. ``GET /search?ver=1&man=yes&client=pc&keyword=<artist - title>[&duration=<ms>]``
   returns ``candidates[]`` with ``id``, ``accesskey``, ``song``, ``singer``
   and ``duration`` (ms).
2. ``GET /download?ver=1&client=pc&id=..&accesskey=..&fmt=krc&charset=utf8``
   returns ``content``: base64 of ``b"krc1"`` + XOR-obfuscated zlib data.
3. KRC lines are ``[line_start,line_dur]<offset,dur,0>text...`` where word
   offsets are relative to the line start.

KRC files open with timed, non-sung lines: a ``Title - Artist`` heading, credits
(``作词：``, ``Lyrics by：``) and sometimes a copyright notice (``【...】``).
``strip_leading_credits`` drops that leading run so neither the LRC base nor the
word layer carries it.
"""
from __future__ import annotations

import base64
import difflib
import logging
import re
import unicodedata
import zlib
from typing import Optional

import httpx

from config import settings
from services.chinese_lyrics_service import ChineseLyricsService
from services.lyrics_types import (
    CLIENT_USER_AGENT,
    InferredSong,
    LyricsPayload,
    build_httpx_client_kwargs,
)
from services.lyricsfile_builder import TimedLine, TimedWord, clean_lines, lines_to_lrc, word_alternative

logger = logging.getLogger(__name__)

_KRC_KEY = bytes([64, 71, 97, 119, 94, 50, 116, 71, 81, 54, 49, 45, 206, 210, 110, 105])
_KRC_LINE_RE = re.compile(r"^\[(\d+),(\d+)\](.*)$")
_KRC_WORD_RE = re.compile(r"<(\d+),(\d+),\d+>([^<]*)")
_ARTIST_SPLIT_RE = re.compile(r"\s*(?:,|&|/|、|;|\bfeat\.?|\bft\.?|\bx\b|和)\s*", re.IGNORECASE)
_MAX_CANDIDATES = 5
# "<role>：names" credit rows. Matched only in the leading run before the lyrics.
_CREDIT_RE = re.compile(
    r"^(?:作?词|作?曲|填词|谱曲|编曲|作编曲|制作人?|监制|出品人?|发行|企划|统筹|混音|录音|母带|和声|演唱|原唱|OP|SP"
    r"|[a-z ]{0,20}\bby|lyricists?|composers?|producers?|arrangers?|writers?|vocals?)\s*[:：]",
    re.IGNORECASE,
)
_NOTICE_RE = re.compile(r"^【.*】$")
_BRACKETED_RE = re.compile(r"\([^)]*\)|（[^）]*）|\[[^\]]*\]|【[^】]*】")
_chinese = ChineseLyricsService()


class KugouLyricsProvider:
    name = "kugou"
    timeout_seconds = 10.0

    async def fetch(self, inferred_song: InferredSong, **kwargs) -> Optional[LyricsPayload]:
        if not inferred_song.title.strip():
            return None
        base = settings.kugou_lyrics_api_url.rstrip("/")
        keyword = f"{inferred_song.artist} - {inferred_song.title}" if inferred_song.artist else inferred_song.title
        params = {"ver": 1, "man": "yes", "client": "pc", "keyword": keyword, "hash": ""}
        if inferred_song.duration:
            params["duration"] = inferred_song.duration * 1000
        async with httpx.AsyncClient(
            headers={"User-Agent": CLIENT_USER_AGENT}, **build_httpx_client_kwargs(5)
        ) as client:
            response = await client.get(f"{base}/search", params=params)
            response.raise_for_status()
            data = response.json()
            candidates = data.get("candidates") if isinstance(data, dict) else None
            candidate = _match_candidate(candidates if isinstance(candidates, list) else [], inferred_song)
            if candidate is None:
                return None
            response = await client.get(
                f"{base}/download",
                params={
                    "ver": 1, "client": "pc", "id": candidate["id"], "accesskey": candidate["accesskey"],
                    "fmt": "krc", "charset": "utf8",
                },
            )
            response.raise_for_status()
            data = response.json()
        content = data.get("content") if isinstance(data, dict) else None
        krc = decode_krc(content) if isinstance(content, str) else None
        if krc is None:
            return None
        lines = strip_leading_credits(
            parse_krc(krc),
            titles=(inferred_song.title, str(candidate.get("song") or "")),
            artists=(inferred_song.artist or "", str(candidate.get("singer") or "")),
        )
        lrc = lines_to_lrc(lines)
        if not lrc:
            return None
        song = InferredSong(
            title=str(candidate.get("song") or inferred_song.title),
            artist=str(candidate.get("singer") or inferred_song.artist or "") or None,
            source=inferred_song.source,
            duration=inferred_song.duration,
        )
        alternative = word_alternative(lines, provider=self.name, title=song.title, artist=song.artist)
        return LyricsPayload(
            lyrics=lrc,
            is_synced=True,
            provider=self.name,
            inferred_song=song,
            provider_score=120.0,
            provider_details={"kugou_id": str(candidate["id"]), "duration_ms": candidate.get("duration")},
            alternatives=(alternative,) if alternative else (),
        )


def decode_krc(content: str) -> Optional[str]:
    """Decode KuGou's base64 ``krc1`` container; None when malformed."""
    try:
        raw = base64.b64decode(content, validate=True)
    except ValueError:
        return None
    if raw[:4] != b"krc1":
        return None
    try:
        data = zlib.decompress(bytes(byte ^ _KRC_KEY[i % 16] for i, byte in enumerate(raw[4:])))
        return data.decode("utf-8-sig")
    except (zlib.error, UnicodeDecodeError):
        return None


def parse_krc(text: str) -> list[TimedLine]:
    lines = []
    for raw in text.splitlines():
        match = _KRC_LINE_RE.match(raw.strip())
        if match is None:
            continue
        start, duration = int(match.group(1)), int(match.group(2))
        words = tuple(
            TimedWord(word.group(3), start + int(word.group(1)), start + int(word.group(1)) + int(word.group(2)))
            for word in _KRC_WORD_RE.finditer(match.group(3))
        )
        lines.append(TimedLine(start, words, start + duration))
    return clean_lines(lines)


def strip_leading_credits(
    lines: list[TimedLine], *, titles: tuple[str, ...], artists: tuple[str, ...]
) -> list[TimedLine]:
    """Drop the heading, credit and notice lines that open a KRC file.

    Only the leading run is removed, so a lyric that happens to contain a colon
    or the song title later in the song is kept. If every line looks like a
    credit the input is returned unchanged rather than emptied.
    """
    names = _heading_names(titles) | _heading_names(artists)
    for index, line in enumerate(lines):
        # A heading must open the file; later the title may be a sung line.
        if not _is_credit_line(line.text, names if index == 0 else set()):
            return lines[index:] if index else lines
    return lines


def _heading_names(values: tuple[str, ...]) -> set[str]:
    return {_normalize(_BRACKETED_RE.sub("", value)) for value in values} - {""}


def _is_credit_line(text: str, heading_names: set[str]) -> bool:
    text = text.strip()
    if _CREDIT_RE.match(text) or _NOTICE_RE.match(text):
        return True
    if not heading_names:
        return False
    # "忘情水 - 刘德华", "陈慧娴 - 千千阕歌", "Beat It (Single Version)": the whole
    # line, or either side of " - ", names the song or the singer.
    parts = [text, *text.split(" - ")] if " - " in text else [text]
    return any(_normalize(_BRACKETED_RE.sub("", part)) in heading_names for part in parts)


def _normalize(value: str) -> str:
    value = _chinese.simplify_text(unicodedata.normalize("NFKC", value)).casefold()
    return "".join(re.findall(r"\w+", value))


def _artists(value: str) -> list[str]:
    return [name for name in (_normalize(part) for part in _ARTIST_SPLIT_RE.split(value or "")) if name]


def _match_candidate(candidates: list, song: InferredSong) -> Optional[dict]:
    """Pick the first candidate (KuGou ranks them) whose metadata matches."""
    title = _normalize(song.title)
    wanted_artists = _artists(song.artist or "")
    for candidate in candidates[:_MAX_CANDIDATES]:
        if not isinstance(candidate, dict) or not candidate.get("id") or not candidate.get("accesskey"):
            continue
        candidate_title = _normalize(str(candidate.get("song") or ""))
        if not candidate_title or not (
            candidate_title == title
            or difflib.SequenceMatcher(None, candidate_title, title).ratio() >= 0.85
        ):
            continue
        if wanted_artists:
            singer = _normalize(str(candidate.get("singer") or ""))
            if not singer or not any(name in singer or singer in name for name in wanted_artists):
                continue
        if song.duration:
            try:
                length = float(candidate.get("duration")) / 1000
            except (TypeError, ValueError):
                continue
            # Media may be a music video, longer than the recording, never shorter.
            if not 0 < length <= song.duration + 4:
                continue
        return candidate
    logger.debug("KuGou found no matching candidate title=%r artist=%r", song.title, song.artist)
    return None
