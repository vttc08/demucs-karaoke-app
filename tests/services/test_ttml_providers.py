import httpx
import pytest

from config import settings
from services.lyrics_providers import BetterLyricsProvider, BiniLyricsProvider
from services.lyrics_service import LyricsService
from services.lyrics_types import InferredSong

TTML = ('<tt><body dur="3:00"><div><p begin="0:01" end="0:03">'
        '<span begin="1s" end="2s">你</span><span begin="2s" end="3s">好</span>'
        '</p></div></body></tt>')


def mock_http(monkeypatch, handler):
    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(
        **kwargs, transport=httpx.MockTransport(handler)))


@pytest.mark.asyncio
async def test_betterlyrics_duration_and_upgrade(monkeypatch):
    def respond(request):
        assert request.url.host == "instance.test"
        assert request.url.path == "/lyrics/getLyrics"
        assert dict(request.url.params) == {"a": "Artist", "s": "Song", "d": "180"}
        return httpx.Response(200, json={"ttml": TTML})

    mock_http(monkeypatch, respond)
    monkeypatch.setattr(settings, "betterlyrics_api_url", "https://instance.test/lyrics/")
    result = await LyricsService(providers=[BetterLyricsProvider()]).resolve_lyrics(
        "Song", "Artist", infer=False, duration=180)
    assert result.lyrics == "[00:01.00]你好"
    assert result.alternatives[0].lyrics == TTML


@pytest.mark.asyncio
@pytest.mark.parametrize("status,xml,expected", [
    (200, TTML.replace('dur="3:00"', 'dur="4:36"'), None),
    (200, "<tt><body><p begin='2s'>Good morning</p></body></tt>", "[00:02.00]Good morning"),
    (200, "<broken", None),
    (401, "", None),
    (404, "", None),
])
async def test_betterlyrics_fallbacks(monkeypatch, status, xml, expected):
    monkeypatch.setattr(settings, "betterlyrics_api_key", "")
    mock_http(monkeypatch, lambda request: httpx.Response(status, json={"ttml": xml}))
    result = await BetterLyricsProvider().fetch(InferredSong("Song", "Artist", "input", 180))
    if expected is None:
        assert result is None
    else:
        assert result.lyrics == expected and not result.alternatives


@pytest.mark.asyncio
@pytest.mark.parametrize("path,succeeds", [("/s/example.ttml", True), ("https://other.test/song", False)])
async def test_binilyrics_recording_and_download_origin(monkeypatch, path, succeeds):
    monkeypatch.setattr(settings, "binilyrics_api_url", "https://instance.test/api/v1")
    row = dict(track_name="SONG", artist_name="ARTIST", duration=180,
               isrc="USABC1200001", lyricsUrl=path)
    requests = []

    def respond(request):
        requests.append(request.url.path)
        if request.url.path == "/api/v1":
            assert dict(request.url.params) == {"artist": "Artist", "track": "Song", "duration": "180"}
            return httpx.Response(200, json={"results": [
                dict(row, duration=210, lyricsUrl="/wrong"), dict(row, track_name="Remix", lyricsUrl="/wrong"), row]})
        assert request.url.host == "instance.test" and request.url.path == "/s/example.ttml"
        return httpx.Response(200, text=TTML)

    mock_http(monkeypatch, respond)
    result = await BiniLyricsProvider().fetch(InferredSong("Song", "Artist", "input", 180))
    if succeeds:
        assert result.lyrics == "[00:01.00]你好"
        assert result.isrc == row["isrc"] and result.alternatives[0].lyrics == TTML
    else:
        assert requests == ["/api/v1"] and result is None


@pytest.mark.asyncio
@pytest.mark.parametrize("second_duration,expected_hit", [(178, True), (215, False), (None, False)])
async def test_binilyrics_album_editions_without_request_duration(monkeypatch, second_duration, expected_hit):
    row = dict(track_name="good 4 u", artist_name="Olivia Rodrigo", duration=178,
               lyricsUrl="/s/USUG12101245.ttml", isrc="USUG12101245")

    def respond(request):
        if request.url.path == "/api/v1":
            assert "duration" not in request.url.params
            return httpx.Response(200, json={"results": [
                dict(row, track_name="good 4 u (Mixed)", duration=97),
                row,
                dict(row, duration=second_duration, lyricsUrl="/s/USUG12101253.ttml", isrc="USUG12101253"),
            ]})
        assert expected_hit and request.url.path == row["lyricsUrl"]
        return httpx.Response(200, text=TTML)

    monkeypatch.setattr(settings, "binilyrics_api_url", "https://instance.test/api/v1")
    mock_http(monkeypatch, respond)
    result = await BiniLyricsProvider().fetch(InferredSong("good 4 u", "olivia rodrigo", "input"))
    if expected_hit:
        assert result.isrc == row["isrc"] and result.alternatives[0].lyrics == TTML
    else:
        assert result is None
