"""Lyricsfile (LRCLIB YAML) parsing helpers.

Lyricsfile 1.0 spec: https://github.com/tranxuanthang/lyricsfile/blob/main/SPECIFICATION.md

Output mirrors ``services.ttml_parser.parse_ttml_to_whisperx_segments`` so both
word-timed formats convert into the same canonical JSON segments.
"""
from __future__ import annotations

import math
from typing import Any

import yaml

from models import MAX_INLINE_LYRICS_CHARS

SUPPORTED_VERSION = "1.0"


class LyricsfileParseError(ValueError):
    """Raised when a Lyricsfile document cannot be parsed into lyric cues."""


class _LyricsfileLoader(yaml.SafeLoader):
    depth = 0

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise LyricsfileParseError("Lyricsfile cannot contain YAML aliases")
        if self.depth >= 32:
            raise LyricsfileParseError("Lyricsfile nesting exceeds 32 levels")
        self.depth += 1
        try:
            node = super().compose_node(parent, index)
        finally:
            self.depth -= 1
        if node.tag == "tag:yaml.org,2002:merge":
            raise LyricsfileParseError("Lyricsfile cannot contain YAML merge keys")
        return node


def load_lyricsfile(text: str) -> dict[str, Any]:
    """Safely load and structurally validate a Lyricsfile document."""
    if len(text or "") > MAX_INLINE_LYRICS_CHARS:
        raise LyricsfileParseError("Lyricsfile exceeds the inline lyrics size limit")
    value = str(text or "").strip()
    if not value:
        raise LyricsfileParseError("Lyricsfile is empty")
    try:
        document = yaml.load(value, Loader=_LyricsfileLoader)
    except LyricsfileParseError:
        raise
    except (yaml.YAMLError, ValueError, OverflowError) as exc:
        raise LyricsfileParseError(f"Lyricsfile is not valid YAML: {exc}") from exc
    if not isinstance(document, dict):
        raise LyricsfileParseError("Lyricsfile top level must be a mapping")
    if str(document.get("version")) != SUPPORTED_VERSION:
        raise LyricsfileParseError(f"Unsupported Lyricsfile version: {document.get('version')!r}")
    if not isinstance(document.get("metadata"), dict):
        raise LyricsfileParseError("Lyricsfile metadata must be a mapping")
    lines = document.get("lines")
    if lines is not None and not isinstance(lines, list):
        raise LyricsfileParseError("Lyricsfile lines must be a sequence")
    return document


def is_valid_lyricsfile(text: str) -> bool:
    """Return True when text is a structurally valid Lyricsfile 1.0 document."""
    try:
        load_lyricsfile(text)
    except LyricsfileParseError:
        return False
    return True


def has_word_level_timing(text: str) -> bool:
    """Return whether every non-empty line has explicitly timed words.

    Mirrors the strict TTML upgrade check: line-only Lyricsfiles are no better
    than LRC, so they are not offered as a word-synced upgrade.
    """
    try:
        document = load_lyricsfile(text)
    except LyricsfileParseError:
        return False

    line_count = 0
    for line in document.get("lines") or []:
        if not isinstance(line, dict) or not str(line.get("text") or "").strip():
            continue
        line_count += 1
        words = line.get("words")
        if not isinstance(words, list) or not words:
            return False
        for word in words:
            if not isinstance(word, dict) or _ms(word.get("start_ms")) is None:
                return False
            end = _ms(word.get("end_ms"))
            if end is not None and end < _ms(word.get("start_ms")):
                return False
    return line_count > 0


def parse_lyricsfile_to_whisperx_segments(text: str) -> list[dict[str, Any]]:
    """Convert Lyricsfile lines into WhisperX-style segments (seconds)."""
    document = load_lyricsfile(text)
    rows = [row for row in document.get("lines") or [] if isinstance(row, dict)]

    segments: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        line_text = " ".join(str(row.get("text") or "").split())
        start = _ms(row.get("start_ms"))
        if not line_text or start is None:
            continue
        end = _ms(row.get("end_ms"))
        next_start = _next_line_start(rows, index)
        words = _parse_words(row.get("words"), line_start=start, line_end=end, next_start=next_start)
        if end is None:
            end = words[-1]["end"] if words else (next_start if next_start is not None else start)
        end = max(end, start)
        if not words:
            words = [{"word": line_text, "start": start, "end": end}]
        segments.append(
            {
                "start": round(start, 3),
                "end": round(end, 3),
                "text": line_text,
                "words": words,
            }
        )

    if not segments:
        raise LyricsfileParseError("Lyricsfile contains no timed lines")
    segments.sort(key=lambda segment: float(segment["start"]))
    return segments


def _parse_words(
    raw_words: object,
    *,
    line_start: float,
    line_end: float | None,
    next_start: float | None,
) -> list[dict[str, Any]]:
    if not isinstance(raw_words, list):
        return []
    entries = [word for word in raw_words if isinstance(word, dict)]
    words: list[dict[str, Any]] = []
    previous_end = line_start
    for index, raw_word in enumerate(entries):
        word_text = str(raw_word.get("text") or "").strip()
        if not word_text:
            continue
        start = _ms(raw_word.get("start_ms"))
        if start is None:
            start = previous_end
        end = _ms(raw_word.get("end_ms"))
        if end is None:
            following = next((_ms(w.get("start_ms")) for w in entries[index + 1 :]), None)
            end = following if following is not None else (line_end if line_end is not None else next_start)
            if end is None:
                end = start
        end = max(end, start)
        words.append({"word": word_text, "start": round(start, 3), "end": round(end, 3)})
        previous_end = end
    return words


def _next_line_start(rows: list[dict[str, Any]], index: int) -> float | None:
    for row in rows[index + 1 :]:
        start = _ms(row.get("start_ms"))
        if start is not None:
            return start
    return None


def _ms(value: object) -> float | None:
    """Convert a non-negative integer millisecond value to seconds."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return float(value) / 1000.0
