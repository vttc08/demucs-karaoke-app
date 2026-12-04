"""Contract for post-selection lyrics upgrades.

An upgrader runs once on the winning payload (never on every candidate) and
may add word-timed ``LyricsAlternative`` values. Failures must never drop the
base lyrics; the resolver treats any exception as "no upgrade".
"""
from __future__ import annotations

from typing import Protocol

from services.lyrics_types import LyricsAlternative, LyricsPayload


class LyricsUpgrader(Protocol):
    name: str

    def applies(self, payload: LyricsPayload) -> bool:
        """Cheap, synchronous check; no network."""

    async def upgrade(self, payload: LyricsPayload) -> tuple[LyricsAlternative, ...]:
        """Return extra alternatives (possibly empty)."""
