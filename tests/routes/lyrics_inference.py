"""Route tests for metadata inference endpoints."""
from .common import *

import routes.lyrics as lyrics_routes
import routes.search as search_routes
from services.lyrics_types import InferredSong


class _FakeLyricsService:
    def __init__(self, payload=None):
        self.payload = payload
        self.infer_calls = []
        self.resolve_calls = []

    async def infer_song_metadata(self, title, artist=None, channel=None):
        self.infer_calls.append({"title": title, "artist": artist, "channel": channel})
        return InferredSong(title=f"parsed {title}", artist="Parsed Artist", source="regex")

    async def resolve_lyrics(self, title, artist=None, youtube_title=None, infer=True, channel=None):
        self.resolve_calls.append(
            {"title": title, "artist": artist, "youtube_title": youtube_title, "infer": infer, "channel": channel}
        )
        return self.payload


def test_search_infer_accepts_channel(client, monkeypatch):
    fake = _FakeLyricsService()
    monkeypatch.setattr(search_routes, "lyrics_service", fake)
    response = client.get("/api/search/infer", params={"title": "Raw Title", "channel": "Some Channel"})
    assert response.status_code == 200
    assert response.json() == {"title": "parsed Raw Title", "artist": "Parsed Artist", "source": "regex"}
    assert fake.infer_calls == [{"title": "Raw Title", "artist": None, "channel": "Some Channel"}]


def test_search_infer_without_channel_keeps_response_shape(client, monkeypatch):
    fake = _FakeLyricsService()
    monkeypatch.setattr(search_routes, "lyrics_service", fake)
    response = client.get("/api/search/infer", params={"title": "Raw Title"})
    assert response.status_code == 200
    assert set(response.json()) == {"title", "artist", "source"}
    assert fake.infer_calls == [{"title": "Raw Title", "artist": None, "channel": None}]


def test_lyrics_resolve_forwards_channel(client, monkeypatch):
    fake = _FakeLyricsService(payload=None)
    monkeypatch.setattr(lyrics_routes, "lyrics_service", fake)
    response = client.post(
        "/api/lyrics/resolve",
        json={"title": "Song", "youtube_title": "Raw Title", "channel": "Chan"},
    )
    assert response.status_code == 200
    assert fake.resolve_calls[0]["channel"] == "Chan"
    assert fake.infer_calls == [{"title": "Raw Title", "artist": None, "channel": "Chan"}]
    assert response.json()["status"] == "not_found"


def test_lyrics_resolve_not_found_honours_infer_false(client, monkeypatch):
    fake = _FakeLyricsService(payload=None)
    monkeypatch.setattr(lyrics_routes, "lyrics_service", fake)
    response = client.post(
        "/api/lyrics/resolve",
        json={"title": "My Search", "artist": "Typed Artist", "infer": False, "channel": "Chan"},
    )
    assert response.status_code == 200
    body = response.json()
    assert fake.infer_calls == []
    assert (body["status"], body["title"], body["artist"], body["source"]) == (
        "not_found",
        "My Search",
        "Typed Artist",
        "input",
    )
