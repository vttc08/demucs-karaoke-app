"""Registry of word-timed lyrics transport formats (TTML, Lyricsfile).

Providers return these formats as raw text in ``LyricsAlternative`` values.
They are validated when lyrics are resolved and converted to the canonical
``{"segments": [...]}`` JSON sidecar when lyrics are saved. Adding a format
means adding one entry here plus its parser module.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional

from services import lyricsfile_parser, ttml_parser
from services.lyrics_types import LyricsAlternative

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TimedLyricsFormat:
    """Validation and parsing hooks for one word-timed lyrics format."""

    name: str
    aliases: frozenset[str]
    label: str
    is_valid: Callable[[str], bool]
    has_word_timing: Callable[[str], bool]
    parse: Callable[[str], list[dict[str, Any]]]
    parse_error: type[ValueError]
    invalid_message: str


TTML = TimedLyricsFormat(
    name="ttml",
    aliases=frozenset({"ttml", "xml"}),
    label="TTML",
    is_valid=ttml_parser.is_valid_xml,
    has_word_timing=ttml_parser.has_word_level_timing,
    parse=ttml_parser.parse_ttml_to_whisperx_segments,
    parse_error=ttml_parser.TTMLParseError,
    invalid_message="TTML lyrics must be valid XML",
)

LYRICSFILE = TimedLyricsFormat(
    name="lyricsfile",
    aliases=frozenset({"lyricsfile", "yaml", "yml"}),
    label="Lyricsfile",
    is_valid=lyricsfile_parser.is_valid_lyricsfile,
    has_word_timing=lyricsfile_parser.has_word_level_timing,
    parse=lyricsfile_parser.parse_lyricsfile_to_whisperx_segments,
    parse_error=lyricsfile_parser.LyricsfileParseError,
    invalid_message="Lyricsfile lyrics must be a valid Lyricsfile 1.0 YAML document",
)

# Detection order matters: XML is checked first because it is cheap and unambiguous.
TIMED_FORMATS: tuple[TimedLyricsFormat, ...] = (TTML, LYRICSFILE)
WORD_SYNCED_FORMAT_NAMES = frozenset(fmt.name for fmt in TIMED_FORMATS)
ACCEPTED_FORMAT_NAMES = frozenset(alias for fmt in TIMED_FORMATS for alias in fmt.aliases)


def get_format(name: Optional[str]) -> Optional[TimedLyricsFormat]:
    """Return the registered format for a name or alias (case-insensitive)."""
    normalized = (name or "").strip().lower()
    for fmt in TIMED_FORMATS:
        if normalized in fmt.aliases:
            return fmt
    return None


def detect_format(text: str) -> Optional[TimedLyricsFormat]:
    """Sniff the format of raw text; None when it is not a timed transport format."""
    if text.lstrip().startswith("<"):
        return TTML if TTML.is_valid(text) else None
    if "version" in text and "metadata" in text and LYRICSFILE.is_valid(text):
        return LYRICSFILE
    return None


def resolve_format(text: str, requested_format: Optional[str]) -> Optional[TimedLyricsFormat]:
    """Use the declared format when it is registered, otherwise sniff the content."""
    if (requested_format or "").strip().lower() in {"", "auto"}:
        return detect_format(text)
    return get_format(requested_format)


def to_canonical_json(text: str, requested_format: Optional[str]) -> Optional[str]:
    """Convert a timed transport format into canonical JSON segments.

    Returns None when the text is not a registered timed format (LRC, plain
    text, JSON pass through unchanged). Raises ValueError with a user-facing
    message when the text claims a timed format but cannot be parsed.
    """
    fmt = resolve_format(text, requested_format)
    if fmt is None:
        return None
    if not fmt.is_valid(text):
        raise ValueError(fmt.invalid_message)
    try:
        segments = fmt.parse(text)
    except fmt.parse_error as exc:
        raise ValueError(str(exc)) from exc
    if not segments:
        raise ValueError(f"{fmt.label} lyrics did not contain any timed lyric cues")
    return json.dumps({"segments": segments}, ensure_ascii=False, indent=2)


def is_word_synced_alternative(alternative: LyricsAlternative) -> bool:
    """True for alternatives in a registered word-timed format."""
    return alternative.format in WORD_SYNCED_FORMAT_NAMES


def validate_alternative(alternative: LyricsAlternative) -> Optional[LyricsAlternative]:
    """Return the alternative with a canonical format name, or None when unusable.

    Unknown formats and documents without word-level timing are dropped, so a
    bad upgrade never reaches the UI and the base lyrics stay usable.
    """
    text = (alternative.lyrics or "").strip()
    if not text:
        return None
    declared = (alternative.format or "").strip().lower()
    fmt = detect_format(text) if declared in {"", "auto"} else get_format(declared)
    if fmt is None:
        if declared in {"lrc", "txt", "json"}:
            return alternative
        logger.info(
            "Dropping lyrics alternative with unknown format provider=%s format=%r",
            alternative.provider,
            alternative.format,
        )
        return None
    try:
        valid = fmt.is_valid(text) and fmt.has_word_timing(text)
    except Exception:  # pragma: no cover - parsers are defensive; never break resolution
        logger.exception("Lyrics alternative validation crashed provider=%s format=%s", alternative.provider, fmt.name)
        valid = False
    if not valid:
        logger.info(
            "Dropping lyrics alternative without valid word timing provider=%s format=%s",
            alternative.provider,
            fmt.name,
        )
        return None
    if fmt.name == alternative.format and text == alternative.lyrics:
        return alternative
    return LyricsAlternative(lyrics=text, format=fmt.name, provider=alternative.provider, is_synced=True)


def validate_alternatives(alternatives: Iterable[LyricsAlternative]) -> tuple[LyricsAlternative, ...]:
    """Validate a batch of alternatives, keeping order and dropping unusable ones."""
    kept: list[LyricsAlternative] = []
    for alternative in alternatives:
        if not isinstance(alternative, LyricsAlternative):
            continue
        validated = validate_alternative(alternative)
        if validated is not None:
            kept.append(validated)
    return tuple(kept)
