"""ISRC → word-timed TTML upgrade via the lyrics-storage service (binimum).

``fetch_ttml_by_isrc`` is public: built-in and custom providers may call it
directly. ``IsrcTtmlUpgrader`` runs it automatically on a winning payload that
carries an ``isrc`` but no word-synced alternative yet.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional

from config import settings
from services import lyrics_types as ls_module
from services.lyrics_types import LyricsAlternative, LyricsPayload
from services.timed_lyrics_formats import is_word_synced_alternative
from services.ttml_parser import (
    TTMLParseError,
    has_word_level_timing,
    is_valid_xml,
    parse_ttml_to_whisperx_segments,
)

logger = logging.getLogger(__name__)

LYRICS_STORAGE_PROVIDER = "lyrics-storage"


async def fetch_ttml_by_isrc(isrc: str) -> Optional[str]:
    """Fetch validated word-timed TTML for an ISRC, or None when unavailable."""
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


class IsrcTtmlUpgrader:
    """Adds a TTML alternative to synced payloads that carry an ISRC."""

    name = LYRICS_STORAGE_PROVIDER

    def applies(self, payload: LyricsPayload) -> bool:
        if not payload.isrc or not payload.is_synced or payload.isrc_ttml_attempted:
            return False
        if not settings.lyrics_ttml_storage_url.strip():
            return False
        return not any(is_word_synced_alternative(alt) for alt in payload.alternatives)

    async def upgrade(self, payload: LyricsPayload) -> tuple[LyricsAlternative, ...]:
        ttml = await fetch_ttml_by_isrc(str(payload.isrc))
        if not ttml:
            return ()
        return (
            LyricsAlternative(
                lyrics=ttml,
                format="ttml",
                provider=LYRICS_STORAGE_PROVIDER,
                is_synced=True,
            ),
        )
