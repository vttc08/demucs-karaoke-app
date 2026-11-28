"""Tests for YouTubeTitleInferrer and LyricsService metadata inference wiring."""
from .common import *

from services.lyrics_inference import YouTubeTitleInferrer
from services.lyrics_types import InferredSong
from services.metadata_providers.base import MetadataCandidate, MetadataProvider
from services.metadata_resolver import MetadataResolver


def _run(coro):
    return asyncio.run(coro)


def test_inferrer_returns_local_parse_without_key():
    inferrer = YouTubeTitleInferrer(known_artists_provider=lambda: frozenset())
    song = _run(inferrer.infer("Marshmello & Anne-Marie - FRIENDS (Lyrics)"))
    assert (song.title, song.artist, song.source) == ("FRIENDS", "Marshmello & Anne-Marie", "regex")


def test_inferrer_reports_input_source_when_no_artist_found():
    inferrer = YouTubeTitleInferrer(known_artists_provider=lambda: frozenset())
    song = _run(inferrer.infer("Kissing Everywhere"))
    assert (song.title, song.artist, song.source) == ("Kissing Everywhere", None, "input")


def test_inferrer_uses_channel_evidence():
    inferrer = YouTubeTitleInferrer(known_artists_provider=lambda: frozenset())
    song = _run(inferrer.infer("荷塘月色", channel="凤凰传奇 - Topic"))
    assert (song.title, song.artist) == ("荷塘月色", "凤凰传奇")


def test_inferrer_never_returns_unmatched_channel_as_artist():
    inferrer = YouTubeTitleInferrer(known_artists_provider=lambda: frozenset())
    song = _run(inferrer.infer("我的歌声里 曲婉婷 (歌词版)", channel="GM Lyric"))
    assert song.artist != "GM Lyric"


def test_inferrer_uses_library_artists():
    inferrer = YouTubeTitleInferrer(known_artists_provider=lambda: frozenset({"Eagles"}))
    song = _run(inferrer.infer("Hotel California - Eagles (Karaoke Version)"))
    assert (song.title, song.artist) == ("Hotel California", "Eagles")


def test_inferrer_survives_library_lookup_failure():
    def broken():
        raise RuntimeError("db down")

    inferrer = YouTubeTitleInferrer(known_artists_provider=broken)
    song = _run(inferrer.infer("Sia - Chandelier (Official Video)"))
    assert (song.title, song.artist) == ("Chandelier", "Sia")


class _FakeProvider(MetadataProvider):
    def __init__(self, name, candidates, priority=10):
        self.name = name
        self.priority = priority
        super().__init__(rate_per_second=100.0, burst=100)
        self._candidates = candidates
        self.queries = []

    async def search(self, query):
        self.queries.append(query)
        return [
            MetadataCandidate(title, artist, duration, rank, self.name)
            for rank, (title, artist, duration) in enumerate(self._candidates)
        ]


def _online_inferrer(*providers, known=frozenset()):
    resolver = MetadataResolver(lambda: list(providers), budget_seconds=2.0)
    return YouTubeTitleInferrer(known_artists_provider=lambda: known, resolver=resolver, online=True)


def test_inferrer_skips_online_lookup_for_high_confidence_parse():
    provider = _FakeProvider("deezer", [("Chandelier", "Sia", 216)])
    song = _run(_online_inferrer(provider).infer("Chandelier", channel="Sia - Topic"))
    assert (song.title, song.artist, song.source) == ("Chandelier", "Sia", "regex")
    assert provider.queries == []


def test_inferrer_reorients_medium_confidence_parse_online():
    # "Title - Artist" karaoke uploads parse artist-first (medium); the provider fixes the order.
    provider = _FakeProvider("deezer", [("Enchanted", "Taylor Swift", 352)])
    song = _run(_online_inferrer(provider).infer("Enchanted - Taylor Swift (Karaoke)"))
    assert (song.title, song.artist, song.source) == ("Enchanted", "Taylor Swift", "deezer")
    assert provider.queries == ["Enchanted Taylor Swift"]


def test_inferrer_uses_online_match_for_low_confidence_parse():
    provider = _FakeProvider("lrclib", [("平凡之路", "朴树", 301)])
    song = _run(_online_inferrer(provider).infer("朴树 平凡之路"))
    assert (song.title, song.artist, song.source) == ("平凡之路", "朴树", "lrclib")


def test_inferrer_cleans_provider_version_suffix():
    provider = _FakeProvider("deezer", [("Hotel California (2013 Remaster)", "Eagles", 391)])
    song = _run(_online_inferrer(provider).infer("Hotel California - Eagles (Karaoke Version)"))
    assert (song.title, song.artist) == ("Hotel California", "Eagles")


def test_inferrer_falls_back_to_local_when_no_candidate_passes_gate():
    provider = _FakeProvider("deezer", [("Unrelated Song", "Someone Else", 200)])
    song = _run(_online_inferrer(provider).infer("朴树 平凡之路"))
    assert (song.title, song.artist, song.source) == ("朴树 平凡之路", None, "input")


def test_inferrer_respects_online_switch(monkeypatch):
    from config import settings

    provider = _FakeProvider("deezer", [("Enchanted", "Taylor Swift", 352)])
    resolver = MetadataResolver(lambda: [provider], budget_seconds=2.0)
    inferrer = YouTubeTitleInferrer(known_artists_provider=lambda: frozenset(), resolver=resolver)
    monkeypatch.setattr(settings, "metadata_inference_online", False)
    _run(inferrer.infer("Enchanted - Taylor Swift (Karaoke)"))
    assert provider.queries == []


def test_inferrer_detailed_returns_parse_and_trace():
    provider = _FakeProvider("deezer", [("Enchanted", "Taylor Swift", 352)])
    song, parsed, trace = _run(_online_inferrer(provider).infer_detailed("Enchanted - Taylor Swift (Karaoke)"))
    assert song.source == "deezer"
    assert parsed.confidence == "medium"
    assert trace.winner == "deezer" and trace.tried == ["deezer"]


def test_inferrer_passes_duration_to_gate():
    # Title-only upload: accepted only as a weak match with a matching duration.
    provider = _FakeProvider("deezer", [("Kissing Everywhere", "Some Artist", 245)])
    matched = _run(_online_inferrer(provider).infer("Kissing Everywhere", duration=247))
    assert (matched.artist, matched.source) == ("Some Artist", "deezer")
    unmatched = _run(_online_inferrer(provider).infer("Kissing Everywhere", duration=300))
    assert (unmatched.artist, unmatched.source) == (None, "input")


def test_inferrer_trusts_explicit_artist_hint():
    inferrer = YouTubeTitleInferrer(known_artists_provider=lambda: frozenset())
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


def test_lyrics_service_passes_duration_to_inferrer():
    inferrer = _RecordingInferrer()
    service = LyricsService(metadata_inferrer=inferrer, providers=[])
    _run(service.resolve_lyrics(title="Song", youtube_title="Raw", channel="Chan", duration=245))
    assert inferrer.calls == [{"title": "Raw", "artist": None, "channel": "Chan", "duration": 245}]


def test_lyrics_service_resolve_detailed_returns_inferred_song_when_not_found():
    inferrer = _RecordingInferrer()
    service = LyricsService(metadata_inferrer=inferrer, providers=[])
    payload, inferred = _run(service.resolve_lyrics_detailed(title="Song", youtube_title="Raw Title"))
    assert payload is None
    assert inferred == InferredSong(title="Raw Title", artist=None, source="regex")


def test_lyrics_service_resolve_without_inference_ignores_channel():
    inferrer = _RecordingInferrer()
    service = LyricsService(metadata_inferrer=inferrer, providers=[])
    _run(service.resolve_lyrics(title="Song", artist="Artist", channel="Chan", infer=False))
    assert inferrer.calls == []
