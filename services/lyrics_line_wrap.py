"""Rewrap word-timed lyric segments into shorter display lines.

Shared by the split/merge editor and the lyrics sidecar save path so both use
``demucs_svc.lyrics_line_processor`` and keep their existing word timings.
No WhisperX run is needed: the word timings are reassigned to the new lines.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from demucs_svc.lyrics_line_processor import process_lyric_lines
from demucs_svc.whisperx_pipeline import ParsedLyricSegment, _rebuild_segments

logger = logging.getLogger(__name__)


def rewrap_segments(
    segments: list[dict[str, Any]],
    *,
    max_line_length: int,
    max_line_length_cjk: int,
) -> list[dict[str, Any]]:
    """Split long segments and reassign each segment's words to the new lines."""
    lines = [str(segment.get("text", "")).strip() for segment in segments]
    processed_lines = process_lyric_lines(
        [line for line in lines if line],
        max_line_length=max_line_length,
        max_line_length_cjk=max_line_length_cjk,
    )
    if not processed_lines:
        return []

    aligned_words = [word for segment in segments for word in list(segment.get("words") or [])]
    if not aligned_words:
        return [
            {"start": 0.0, "end": 0.0, "text": line, "words": [{"word": line, "start": 0.0, "end": 0.0}]}
            for line in processed_lines
        ]
    processed_segments = [ParsedLyricSegment(text=line, start=0.0, end=0.0) for line in processed_lines]
    return _rebuild_segments(processed_segments, aligned_words)


def rewrap_lyrics_json(
    lyrics_json: str,
    *,
    max_line_length: int,
    max_line_length_cjk: int,
) -> str:
    """Rewrap a canonical ``{"segments": [...]}`` document.

    Returns the input unchanged when the document has no segments, the rewrap
    produces nothing, or the rewrap fails, so it never drops the lyrics.
    """
    try:
        payload = json.loads(lyrics_json)
        segments = payload.get("segments") if isinstance(payload, dict) else None
        if not isinstance(segments, list) or not segments:
            return lyrics_json
        rewrapped = rewrap_segments(
            [segment for segment in segments if isinstance(segment, dict)],
            max_line_length=max_line_length,
            max_line_length_cjk=max_line_length_cjk,
        )
    except Exception:
        logger.exception(
            "Lyrics rewrap failed; keeping original lines max_line_length=%s max_line_length_cjk=%s",
            max_line_length,
            max_line_length_cjk,
        )
        return lyrics_json
    if not rewrapped:
        return lyrics_json
    payload["segments"] = rewrapped
    return json.dumps(payload, ensure_ascii=False, indent=2)
