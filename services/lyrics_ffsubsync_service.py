"""Synchronize lyric lines while retaining each word's position within its line."""
import asyncio
import json
import logging
import math
import shutil
import threading
from pathlib import Path
from uuid import uuid4

import pysubs2

from adapters.ffsubsync import FFSubsyncAdapter
from config import settings

logger = logging.getLogger(__name__)


def _times(row: dict) -> tuple[float, float]:
    if not isinstance(row, dict):
        raise ValueError("Invalid lyric timing")
    start, end = row.get("start"), row.get("end")
    if not all(type(t) in (float, int) and math.isfinite(t) for t in (start, end)) or end < start:
        raise ValueError("Invalid lyric timing")
    return start, end


def build_offset_document(segments: list[dict]) -> list[dict]:
    if not isinstance(segments, list) or not segments:
        raise ValueError("Missing lyric segments")
    lines = []
    for segment in segments:
        start, end = _times(segment)
        words = []
        source_words = segment.get("words", [])
        if not isinstance(source_words, list):
            raise ValueError("Invalid lyric word list")
        for word in source_words:
            word_start, word_end = _times(word)
            if not isinstance(word.get("word"), str):
                raise ValueError("Invalid lyric word")
            words.append({
                "word": word["word"],
                "start_offset": word_start - start,
                "end_offset": word_end - start,
            })
        lines.append({"text": segment.get("text", ""), "start": start, "end": end, "words": words})
    return lines


def segments_to_srt(segments: list[dict]) -> str:
    subs = pysubs2.SSAFile()
    for line in segments:
        event = pysubs2.SSAEvent(start=round(line["start"] * 1000), end=round(line["end"] * 1000))
        event.plaintext = str(line.get("text") or "").strip() or "..."
        if event.is_drawing or not event.plaintext.strip():
            event.text = "..."
        subs.append(event)
    return subs.to_string("srt")


def apply_synced_srt(lines: list[dict], synced_srt: str) -> dict:
    subs = pysubs2.SSAFile.from_string(synced_srt, format_="srt")
    if len(subs) != len(lines):
        raise ValueError("Synchronized SRT line count differs from original lyrics")
    segments = []
    for line, event in zip(lines, subs):
        start = max(0, event.start) / 1000
        end = max(start, event.end / 1000)
        words = []
        for word in line["words"]:
            word_start = min(end, max(start, start + word["start_offset"]))
            word_end = min(end, max(word_start, start + word["end_offset"]))
            words.append({"word": word["word"], "start": round(word_start, 3), "end": round(word_end, 3)})
        segments.append({**line, "start": round(start, 3), "end": round(end, 3), "words": words})
    return {"segments": segments}


def _read_lines(raw: bytes) -> list[dict]:
    doc = json.loads(raw)
    lines = build_offset_document(doc.get("segments") if isinstance(doc, dict) else doc)
    if not any(word["word"].strip() for line in lines for word in line["words"]):
        raise ValueError("Lyrics have no timed words")
    return lines


def is_json_lyrics_path(path: Path | str | None) -> bool:
    """Cheap listing check: JSON lyrics sidecars are always WhisperX-style word timing."""
    return bool(path) and Path(path).suffix.lower() == ".json"


def lyrics_is_word_synced_json(path: Path | str | None) -> bool:
    if not path or Path(path).suffix.lower() != ".json":
        return False
    try:
        _read_lines(Path(path).read_bytes())
    except (ValueError, OSError, TypeError, OverflowError, RecursionError):
        return False
    return True


def sync_lyrics_json(
    lyrics_json_path: Path, vocals_path: Path, *, cancel_event: threading.Event | None = None,
) -> tuple[float | None, int]:
    path = Path(lyrics_json_path)
    raw = path.read_bytes()
    lines = _read_lines(raw)
    job_id = uuid4().hex
    workspace = settings.cache_path / "lyrics_ffsubsync" / job_id
    workspace.mkdir(parents=True)
    temporary = path.with_name(f".{path.name}.{job_id}.tmp")
    backup = workspace.parent / f"{path.stem}.original.json"
    try:
        if not backup.exists():
            try:
                staged_backup = workspace / "original.json"
                staged_backup.write_bytes(raw)
                backup.hardlink_to(staged_backup)
            except FileExistsError:
                pass
        source, synced = workspace / "input.srt", workspace / "synced.srt"
        source.write_text(segments_to_srt(lines), encoding="utf-8")
        offset = FFSubsyncAdapter().sync(vocals_path, source, synced, cancel_event=cancel_event)
        result = apply_synced_srt(lines, synced.read_text(encoding="utf-8-sig"))
        temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        if cancel_event is not None and cancel_event.is_set():
            raise asyncio.CancelledError()
        if path.read_bytes() != raw:
            raise ValueError("Lyrics changed during synchronization")
        shutil.copymode(path, temporary)
        temporary.replace(path)
        logger.info(
            "ffsubsync applied lyrics=%s vocals=%s offset_seconds=%s lines=%s",
            path, vocals_path, offset, len(lines),
        )
        return offset, len(lines)
    finally:
        temporary.unlink(missing_ok=True)
        shutil.rmtree(workspace)
