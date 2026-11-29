"""Cached set of artist names already present in the media library.

Used as keyless evidence by ``services.title_parser`` to tell which half of a
YouTube title is the artist.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

from sqlalchemy import distinct

from models import MediaItem

logger = logging.getLogger(__name__)

_GENERIC_ARTISTS = {"various artists", "various", "unknown", "unknown artist", "未知", "未知歌手", "群星"}


def _default_session_factory():
    from database import SessionLocal

    return SessionLocal()


class KnownArtistsCache:
    """Distinct non-generic ``MediaItem.artist`` values with a short TTL."""

    def __init__(
        self,
        session_factory: Callable = _default_session_factory,
        ttl_seconds: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._session_factory = session_factory
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._artists: frozenset[str] = frozenset()
        self._loaded_at: float | None = None

    def get(self) -> frozenset[str]:
        with self._lock:
            now = self._clock()
            if self._loaded_at is None or now - self._loaded_at >= self._ttl_seconds:
                self._artists = self._load()
                self._loaded_at = now
            return self._artists

    def invalidate(self) -> None:
        with self._lock:
            self._loaded_at = None

    def _load(self) -> frozenset[str]:
        try:
            db = self._session_factory()
            try:
                rows = db.query(distinct(MediaItem.artist)).filter(MediaItem.artist.isnot(None)).all()
            finally:
                db.close()
        except Exception:
            logger.exception("Failed to load known library artists for title parsing")
            return frozenset()
        artists = set()
        for (value,) in rows:
            name = " ".join(str(value or "").split())
            if len(name) < 2 or name.casefold() in _GENERIC_ARTISTS:
                continue
            artists.add(name)
        logger.debug("Loaded known library artists count=%s", len(artists))
        return frozenset(artists)


known_artists = KnownArtistsCache()
