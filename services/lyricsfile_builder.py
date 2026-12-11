"""Build Lyricsfile 1.0 word alternatives from decoded provider timings.

Providers with proprietary word formats (Musixmatch richsync, NetEase YRC,
KuGou KRC, LyricsPlus JSON) decode into ``TimedLine`` values and use these
helpers for the line LRC base and the word-timed alternative. Word text keeps
its source spacing ("Hello " / "world"), so character-timed CJK lyrics stay
unspaced while Latin words keep their separators.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

import yaml

from models import MAX_INLINE_LYRICS_CHARS
from services import lyricsfile_parser
from services.lyrics_types import LyricsAlternative


@dataclass(frozen=True)
class TimedWord:
    text: str
    start_ms: int
    end_ms: Optional[int] = None


@dataclass(frozen=True)
class TimedLine:
    start_ms: int
    words: tuple[TimedWord, ...]
    end_ms: Optional[int] = None

    @property
    def text(self) -> str:
        return " ".join("".join(word.text for word in self.words).split())


def clean_lines(lines: Iterable[TimedLine]) -> list[TimedLine]:
    """Drop empty lines and words, clamp ends, and sort by start time."""
    cleaned = []
    for line in lines:
        words = []
        for word in line.words:
            if not word.text.strip() and words:
                # Spacing chunks belong to the previous word ("Hello" + " ").
                previous = words[-1]
                words[-1] = TimedWord(previous.text + word.text, previous.start_ms, previous.end_ms)
                continue
            if not word.text.strip() or word.start_ms < 0:
                continue
            end = word.end_ms if word.end_ms is None or word.end_ms >= word.start_ms else word.start_ms
            words.append(TimedWord(word.text, int(word.start_ms), None if end is None else int(end)))
        if words and line.start_ms >= 0:
            cleaned.append(TimedLine(int(line.start_ms), tuple(words), line.end_ms))
    cleaned.sort(key=lambda line: line.start_ms)
    return cleaned


def lines_to_lrc(lines: Iterable[TimedLine]) -> str:
    rows = []
    for line in lines:
        if not line.text:
            continue
        minutes, remainder = divmod(round(line.start_ms / 10), 6000)
        rows.append(f"[{minutes:02}:{remainder // 100:02}.{remainder % 100:02}]{line.text}")
    return "\n".join(rows)


def build_lyricsfile(lines: Iterable[TimedLine], *, title: str, artist: Optional[str]) -> str:
    document_lines = []
    for line in lines:
        if not line.text:
            continue
        row: dict = {"text": line.text, "start_ms": line.start_ms}
        if line.end_ms is not None and line.end_ms >= line.start_ms:
            row["end_ms"] = line.end_ms
        row["words"] = [
            {"text": word.text, "start_ms": word.start_ms}
            | ({"end_ms": word.end_ms} if word.end_ms is not None else {})
            for word in line.words
        ]
        document_lines.append(row)
    metadata = {"title": title}
    if artist:
        metadata["artist"] = artist
    document = {"version": "1.0", "metadata": metadata, "lines": document_lines}
    return yaml.safe_dump(document, allow_unicode=True, sort_keys=False, width=1000)


def word_alternative(
    lines: Iterable[TimedLine], *, provider: str, title: str, artist: Optional[str]
) -> Optional[LyricsAlternative]:
    """Return a verified word-timed Lyricsfile alternative, or None."""
    lines = list(lines)
    if not lines:
        return None
    text = build_lyricsfile(lines, title=title, artist=artist)
    if len(text) > MAX_INLINE_LYRICS_CHARS or not lyricsfile_parser.has_word_level_timing(text):
        return None
    # A line whose only "word" is the whole line is line timing, not word timing.
    if all(len(line.words) == 1 for line in lines):
        return None
    return LyricsAlternative(lyrics=text, format="lyricsfile", provider=provider, is_synced=True)
