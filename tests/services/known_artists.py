from .common import *

from services.known_artists import KnownArtistsCache


class _Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def _cache(clock=None, ttl=300.0):
    return KnownArtistsCache(session_factory=TestingSessionLocal, ttl_seconds=ttl, clock=clock or _Clock())


def _add(db_session, artist, path):
    db_session.add(MediaItem(title="Song", artist=artist, media_path=path, missing=False))
    db_session.commit()


def test_known_artists_loads_distinct_library_artists(db_session):
    _add(db_session, "Sia", "/media/a.mp4")
    _add(db_session, "Sia", "/media/b.mp4")
    _add(db_session, "周杰伦", "/media/c.mp4")
    assert _cache().get() == frozenset({"Sia", "周杰伦"})


def test_known_artists_skips_blank_and_generic_names(db_session):
    _add(db_session, None, "/media/a.mp4")
    _add(db_session, "  ", "/media/b.mp4")
    _add(db_session, "Various Artists", "/media/c.mp4")
    _add(db_session, "Unknown", "/media/d.mp4")
    _add(db_session, "X", "/media/e.mp4")
    _add(db_session, "Eagles", "/media/f.mp4")
    assert _cache().get() == frozenset({"Eagles"})


def test_known_artists_caches_until_ttl_expires(db_session):
    clock = _Clock()
    cache = _cache(clock=clock, ttl=60.0)
    _add(db_session, "Sia", "/media/a.mp4")
    assert cache.get() == frozenset({"Sia"})
    _add(db_session, "Eagles", "/media/b.mp4")
    assert cache.get() == frozenset({"Sia"})
    clock.now = 61.0
    assert cache.get() == frozenset({"Sia", "Eagles"})


def test_known_artists_invalidate_forces_reload(db_session):
    cache = _cache()
    _add(db_session, "Sia", "/media/a.mp4")
    assert cache.get() == frozenset({"Sia"})
    _add(db_session, "Eagles", "/media/b.mp4")
    cache.invalidate()
    assert cache.get() == frozenset({"Sia", "Eagles"})


def test_known_artists_returns_empty_when_database_fails():
    def broken_session():
        raise RuntimeError("database unavailable")

    cache = KnownArtistsCache(session_factory=broken_session, ttl_seconds=60.0, clock=_Clock())
    assert cache.get() == frozenset()


def test_queue_add_with_artist_invalidates_known_artists(db_session, monkeypatch):
    from services import known_artists as known_artists_module

    calls = []
    monkeypatch.setattr(known_artists_module.known_artists, "invalidate", lambda: calls.append("invalidate"))
    item = QueueItemCreate(youtube_id="abc123", title="Test Song", artist="Test Artist")
    QueueService().add_to_queue(db_session, item)
    assert calls == ["invalidate"]


def test_media_rename_invalidates_known_artists(db_session, monkeypatch):
    from services import known_artists as known_artists_module
    from services.media_library_maintenance_service import MediaLibraryMaintenanceService

    calls = []
    monkeypatch.setattr(known_artists_module.known_artists, "invalidate", lambda: calls.append("invalidate"))
    media = MediaItem(title="Song", artist="Old", media_path="/media/song.mp4", missing=False)
    db_session.add(media)
    db_session.commit()
    MediaLibraryMaintenanceService().rename_media_item(
        db_session, media.id, title="Song", artist="New", rename_on_disk=False
    )
    assert calls == ["invalidate"]
