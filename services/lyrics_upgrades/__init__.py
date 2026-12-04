"""Lyrics upgrades applied to the selected payload (e.g. ISRC → TTML)."""
from __future__ import annotations

from services.lyrics_upgrades.base import LyricsUpgrader
from services.lyrics_upgrades.isrc_ttml import (
    LYRICS_STORAGE_PROVIDER,
    IsrcTtmlUpgrader,
    fetch_ttml_by_isrc,
)

isrc_ttml_upgrader = IsrcTtmlUpgrader()


def default_upgraders() -> list[LyricsUpgrader]:
    """Upgraders in the order they run."""
    return [isrc_ttml_upgrader]


__all__ = [
    "LYRICS_STORAGE_PROVIDER",
    "IsrcTtmlUpgrader",
    "LyricsUpgrader",
    "default_upgraders",
    "fetch_ttml_by_isrc",
]
