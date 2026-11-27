"""Tests for YouTubeTitleInferrer and LyricsService metadata inference wiring."""
from .common import *

from services.lyrics_inference import YouTubeTitleInferrer
from services.lyrics_types import InferredSong


def _run(coro):
    return asyncio.run(coro)


def _no_lastfm(*_args, **_kwargs):
    raise AssertionError("Last.fm must not be called")


def test_inferrer_returns_local_parse_without_key():
    inferrer = YouTubeTitleInferrer(lastfm_api_key="", known_artists_provider=lambda: frozenset())
    song = _run(inferrer.infer("Marshmello & Anne-Marie - FRIENDS (Lyrics)"))
    assert (song.title, song.artist, song.source) == ("FRIENDS", "Marshmello & Anne-Marie", "regex")


def test_inferrer_reports_input_source_when_no_artist_found():
    inferrer = YouTubeTitleInferrer(lastfm_api_key="", known_artists_provider=lambda: frozenset())
    song = _run(inferrer.infer("Kissing Everywhere"))
    assert (song.title, song.artist, song.source) == ("Kissing Everywhere", None, "input")


def test_inferrer_uses_channel_evidence():
    inferrer = YouTubeTitleInferrer(lastfm_api_key="", known_artists_provider=lambda: frozenset())
    song = _run(inferrer.infer("荷塘月色", channel="凤凰传奇 - Topic"))
    assert (song.title, song.artist) == ("荷塘月色", "凤凰传奇")


def test_inferrer_never_returns_unmatched_channel_as_artist():
    inferrer = YouTubeTitleInferrer(lastfm_api_key="", known_artists_provider=lambda: frozenset())
    song = _run(inferrer.infer("我的歌声里 曲婉婷 (歌词版)", channel="GM Lyric"))
    assert song.artist != "GM Lyric"


def test_inferrer_uses_library_artists():
    inferrer = YouTubeTitleInferrer(lastfm_api_key="", known_artists_provider=lambda: frozenset({"Eagles"}))
    song = _run(inferrer.infer("Hotel California - Eagles (Karaoke Version)"))
    assert (song.title, song.artist) == ("Hotel California", "Eagles")


def test_inferrer_survives_library_lookup_failure():
    def broken():
        raise RuntimeError("db down")

    inferrer = YouTubeTitleInferrer(lastfm_api_key="", known_artists_provider=broken)
    song = _run(inferrer.infer("Sia - Chandelier (Official Video)"))
    assert (song.title, song.artist) == ("Chandelier", "Sia")


def test_inferrer_skips_lastfm_for_confident_local_parse(monkeypatch):
    inferrer = YouTubeTitleInferrer(lastfm_api_key="key", known_artists_provider=lambda: frozenset())
    monkeypatch.setattr(inferrer, "_lookup_lastfm", _no_lastfm)
    song = _run(inferrer.infer("Sia - Chandelier (Official Video)"))
    assert (song.title, song.artist, song.source) == ("Chandelier", "Sia", "regex")


def test_inferrer_uses_lastfm_for_low_confidence_parse(monkeypatch):
    inferrer = YouTubeTitleInferrer(lastfm_api_key="key", known_artists_provider=lambda: frozenset())
    queries = []

    async def fake_lookup(query):
        queries.append(query)
        return InferredSong(title="處處吻", artist="楊千嬅", source="lastfm")

    monkeypatch.setattr(inferrer, "_lookup_lastfm", fake_lookup)
    song = _run(inferrer.infer("Kissing Everywhere"))
    assert queries == ["Kissing Everywhere"]
    assert (song.title, song.artist, song.source) == ("處處吻", "楊千嬅", "lastfm")


def test_inferrer_falls_back_to_local_when_lastfm_misses(monkeypatch):
    inferrer = YouTubeTitleInferrer(lastfm_api_key="key", known_artists_provider=lambda: frozenset())

    async def miss(_query):
        return None

    monkeypatch.setattr(inferrer, "_lookup_lastfm", miss)
    song = _run(inferrer.infer("朴树 平凡之路"))
    assert (song.title, song.artist, song.source) == ("朴树 平凡之路", None, "input")


def test_inferrer_trusts_explicit_artist_hint():
    inferrer = YouTubeTitleInferrer(lastfm_api_key="", known_artists_provider=lambda: frozenset())
    song = _run(inferrer.infer("Heat Waves (Official Video)", artist="Glass Animals"))
    assert (song.title, song.artist, song.source) == ("Heat Waves", "Glass Animals", "input")


class _RecordingInferrer:
    def __init__(self):
        self.calls = []

    async def infer(self, title, artist=None, **kwargs):
        self.calls.append({"title": title, "artist": artist, **kwargs})
        return InferredSong(title=title, artist=artist, source="regex")


def test_lyrics_service_passes_channel_to_inferrer():
    inferrer = _RecordingInferrer()
    service = LyricsService(metadata_inferrer=inferrer, providers=[])
    _run(service.infer_song_metadata(title="Song", channel="Some Channel"))
    assert inferrer.calls == [{"title": "Song", "artist": None, "channel": "Some Channel"}]


def test_lyrics_service_omits_channel_for_legacy_inferrers():
    inferrer = _RecordingInferrer()
    service = LyricsService(metadata_inferrer=inferrer, providers=[])
    _run(service.infer_song_metadata(title="Song", artist="Artist"))
    assert inferrer.calls == [{"title": "Song", "artist": "Artist"}]


def test_lyrics_service_resolve_forwards_channel():
    inferrer = _RecordingInferrer()
    service = LyricsService(metadata_inferrer=inferrer, providers=[])
    _run(service.resolve_lyrics(title="Song", youtube_title="Raw Title", channel="Chan"))
    assert inferrer.calls == [{"title": "Raw Title", "artist": None, "channel": "Chan"}]


def test_lyrics_service_resolve_without_inference_ignores_channel():
    inferrer = _RecordingInferrer()
    service = LyricsService(metadata_inferrer=inferrer, providers=[])
    _run(service.resolve_lyrics(title="Song", artist="Artist", channel="Chan", infer=False))
    assert inferrer.calls == []
