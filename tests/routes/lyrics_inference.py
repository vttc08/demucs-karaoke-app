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

    async def infer_song_metadata(self, title, artist=None, channel=None, duration=None):
        self.infer_calls.append({"title": title, "artist": artist, "channel": channel, "duration": duration})
        return InferredSong(title=f"parsed {title}", artist="Parsed Artist", source="regex")

    async def resolve_lyrics_detailed(
        self, title, artist=None, youtube_title=None, infer=True, channel=None, duration=None
    ):
        self.resolve_calls.append(
            {
                "title": title,
                "artist": artist,
                "youtube_title": youtube_title,
                "infer": infer,
                "channel": channel,
                "duration": duration,
            }
        )
        inferred = InferredSong(title=f"parsed {youtube_title or title}", artist="Parsed Artist", source="deezer")
        return self.payload, inferred


def test_search_infer_accepts_channel(client, monkeypatch):
    fake = _FakeLyricsService()
    monkeypatch.setattr(search_routes, "lyrics_service", fake)
    response = client.get("/api/search/infer", params={"title": "Raw Title", "channel": "Some Channel"})
    assert response.status_code == 200
    assert response.json() == {"title": "parsed Raw Title", "artist": "Parsed Artist", "source": "regex"}
    assert fake.infer_calls == [{"title": "Raw Title", "artist": None, "channel": "Some Channel", "duration": None}]


def test_search_infer_accepts_duration(client, monkeypatch):
    fake = _FakeLyricsService()
    monkeypatch.setattr(search_routes, "lyrics_service", fake)
    response = client.get("/api/search/infer", params={"title": "Raw Title", "duration": 245})
    assert response.status_code == 200
    assert fake.infer_calls[0]["duration"] == 245


def test_search_infer_rejects_negative_duration(client, monkeypatch):
    monkeypatch.setattr(search_routes, "lyrics_service", _FakeLyricsService())
    response = client.get("/api/search/infer", params={"title": "Raw Title", "duration": -5})
    assert response.status_code == 422


def test_search_infer_without_channel_keeps_response_shape(client, monkeypatch):
    fake = _FakeLyricsService()
    monkeypatch.setattr(search_routes, "lyrics_service", fake)
    response = client.get("/api/search/infer", params={"title": "Raw Title"})
    assert response.status_code == 200
    assert set(response.json()) == {"title", "artist", "source"}
    assert fake.infer_calls == [{"title": "Raw Title", "artist": None, "channel": None, "duration": None}]


def test_lyrics_resolve_forwards_channel(client, monkeypatch):
    fake = _FakeLyricsService(payload=None)
    monkeypatch.setattr(lyrics_routes, "lyrics_service", fake)
    response = client.post(
        "/api/lyrics/resolve",
        json={"title": "Song", "youtube_title": "Raw Title", "channel": "Chan", "duration": 245},
    )
    assert response.status_code == 200
    assert fake.resolve_calls[0]["channel"] == "Chan"
    assert fake.resolve_calls[0]["duration"] == 245
    body = response.json()
    assert body["status"] == "not_found"
    # The not-found response reuses the lookup's inference instead of inferring again.
    assert fake.infer_calls == []
    assert (body["title"], body["artist"], body["source"]) == ("parsed Raw Title", "Parsed Artist", "deezer")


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


def test_lyrics_providers_endpoint_lists_effective_order_for_admin(client, monkeypatch, tmp_path):
    """Admin settings list built-in and custom providers in effective order."""
    from config import settings

    provider_file = tmp_path / "mine.py"
    provider_file.write_text(
        "class LyricsProvider:\n    name = 'mine'\n    timeout_seconds = 8\n\n"
        "    async def fetch(self, inferred_song, **kwargs):\n        return None\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(settings, "musixmatch_token", "")
    monkeypatch.setattr(settings, "lyrics_provider_custom_paths", str(provider_file))
    monkeypatch.setattr(settings, "lyrics_provider_order", '[{"name": "mine"}, {"name": "lrclib", "enabled": false}]')
    monkeypatch.setattr(settings, "lyrics_provider_primary", "mine")

    assert client.get("/api/lyrics/providers").status_code in {401, 403}

    authenticate_admin_client(client)
    response = client.get("/api/lyrics/providers")

    assert response.status_code == 200
    rows = {row["name"]: row for row in response.json()}
    assert [row["name"] for row in response.json()] == [
        "mine", "lrclib", "musixmatch", "netease", "betterlyrics", "binilyrics", "kugou", "lyricsplus",
    ]
    assert rows["mine"]["kind"] == "custom" and rows["mine"]["primary"] is True
    assert rows["mine"]["timeout_seconds"] == 8.0
    assert rows["lrclib"]["enabled"] is False
    assert rows["musixmatch"]["configured"] is False


def test_optional_ttml_provider_toggles(client, monkeypatch):
    from config import settings
    from services.lyrics_service import LyricsService

    authenticate_admin_client(client)
    monkeypatch.setattr(settings, "lyrics_provider_order", "")
    names = {"betterlyrics", "binilyrics"}

    def enabled():
        return {row["name"]: row["enabled"] for row in client.get("/api/lyrics/providers").json()
                if row["name"] in names}

    monkeypatch.setattr(settings, "lyrics_provider_betterlyrics_enabled", False)
    monkeypatch.setattr(settings, "lyrics_provider_binilyrics_enabled", False)
    assert enabled() == dict.fromkeys(names, False)
    monkeypatch.setattr(settings, "lyrics_provider_binilyrics_enabled", True)
    assert enabled() == {"betterlyrics": False, "binilyrics": True}
    for state in (True, False):
        order = [{"name": name, "enabled": state} for name in sorted(names)]
        response = client.patch("/api/settings/", json={"lyrics_provider_order": order})
        assert response.status_code == 200
        assert enabled() == dict.fromkeys(names, state)
        active = {entry.name for entry in LyricsService().build_provider_plan().fallbacks}
        assert active & names == (names if state else set())
        with TestingSessionLocal() as db:
            assert json.loads(db.get(RuntimeSetting, "lyrics_provider_order").value) == order
