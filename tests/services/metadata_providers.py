"""Tests for metadata provider HTTP mapping, the shared LRCLIB client and secret-safe logging."""
from .common import *

from services import lyrics_types
from services.lrclib_client import LrclibClient
from services.metadata_providers.deezer import DeezerMetadataProvider
from services.metadata_providers.lastfm import LastFmMetadataProvider
from services.metadata_providers.lrclib import LrclibMetadataProvider
from services.metadata_providers.ytmusic import YTMusicMetadataProvider
from services.rate_limit import AUTH, RATE_LIMITED, ProviderError, ProviderUnavailable
from services import lyrics_providers as lp_module
from services.lyrics_types import InferredSong


class _Recorder:
    def __init__(self, handler):
        self.requests: list[httpx.Request] = []
        self._handler = handler

    def __call__(self, request):
        self.requests.append(request)
        return self._handler(request)


def _patch_http(monkeypatch, handler):
    recorder = _Recorder(handler)
    real_client = httpx.AsyncClient

    def factory(**kwargs):
        kwargs.pop("proxy", None)
        return real_client(transport=httpx.MockTransport(recorder), **kwargs)

    monkeypatch.setattr(lyrics_types.httpx, "AsyncClient", factory)
    return recorder


def test_deezer_maps_candidates_and_identifies_client(monkeypatch):
    recorder = _patch_http(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            json={"data": [
                {"title": "Chandelier", "artist": {"name": "Sia"}, "duration": 216},
                {"title": "", "artist": {"name": "Nobody"}},
            ]},
        ),
    )
    candidates = asyncio.run(DeezerMetadataProvider().lookup("Sia Chandelier"))
    assert [(c.title, c.artist, c.duration, c.rank) for c in candidates] == [("Chandelier", "Sia", 216, 0)]
    request = recorder.requests[0]
    assert request.url.params["q"] == "Sia Chandelier"
    assert request.headers["user-agent"].startswith("DMKaraoke/")


def test_deezer_quota_error_body_starts_short_cooldown(monkeypatch):
    _patch_http(monkeypatch, lambda request: httpx.Response(200, json={"error": {"code": 4, "message": "Quota"}}))
    provider = DeezerMetadataProvider()
    with pytest.raises(ProviderError) as excinfo:
        asyncio.run(provider.lookup("x"))
    assert excinfo.value.kind == RATE_LIMITED
    assert not provider.health.available()


def test_deezer_respects_enable_setting(monkeypatch):
    monkeypatch.setattr(settings, "metadata_provider_deezer_enabled", False)
    assert DeezerMetadataProvider().unavailable_reason("x") == "disabled"


def test_lastfm_disabled_without_key():
    assert LastFmMetadataProvider(api_key=lambda: "").unavailable_reason("x") == "disabled"


def test_lastfm_invalid_key_is_auth_error_without_leaking_key(monkeypatch, caplog):
    _patch_http(monkeypatch, lambda request: httpx.Response(403, json={"error": 10, "message": "Invalid API key"}))
    provider = LastFmMetadataProvider(api_key=lambda: "SECRETKEY123")
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ProviderError) as excinfo:
            asyncio.run(provider.lookup("Song"))
    assert excinfo.value.kind == AUTH
    assert not provider.health.available()
    # httpx/httpcore log request URLs at INFO; logging_config keeps them at WARNING.
    app_text = "\n".join(
        record.getMessage() for record in caplog.records if not record.name.startswith(("httpx", "httpcore"))
    )
    assert "SECRETKEY123" not in app_text
    assert "SECRETKEY123" not in str(excinfo.value)


def test_lastfm_maps_track_matches(monkeypatch):
    _patch_http(
        monkeypatch,
        lambda request: httpx.Response(
            200, json={"results": {"trackmatches": {"track": {"name": "處處吻", "artist": "楊千嬅"}}}}
        ),
    )
    candidates = asyncio.run(LastFmMetadataProvider(api_key=lambda: "k").lookup("Kissing Everywhere"))
    assert [(c.title, c.artist) for c in candidates] == [("處處吻", "楊千嬅")]


def test_ytmusic_uses_injected_client_and_joins_artists(monkeypatch):
    monkeypatch.setattr(settings, "metadata_provider_ytmusic_enabled", True)

    class FakeYTMusic:
        def search(self, query, filter=None, limit=None):
            assert filter == "songs"
            return [{"title": "FRIENDS", "artists": [{"name": "Marshmello"}, {"name": "Anne-Marie"}], "duration_seconds": 202}]

    provider = YTMusicMetadataProvider(client_factory=FakeYTMusic)
    assert provider.enabled()
    candidates = asyncio.run(provider.lookup("FRIENDS"))
    assert [(c.title, c.artist, c.duration) for c in candidates] == [("FRIENDS", "Marshmello, Anne-Marie", 202)]


def test_ytmusic_failures_map_to_server_error(monkeypatch):
    monkeypatch.setattr(settings, "metadata_provider_ytmusic_enabled", True)

    class Broken:
        def search(self, *args, **kwargs):
            raise RuntimeError("https://music.youtube.com/?key=abc failed")

    provider = YTMusicMetadataProvider(client_factory=Broken)
    with pytest.raises(ProviderError):
        asyncio.run(provider.lookup("x"))
    assert not provider.health.available()


def test_ytmusic_disabled_by_default():
    assert not YTMusicMetadataProvider(client_factory=object).enabled()


def _lrclib_rows(*rows):
    return [
        {"id": index, "trackName": title, "artistName": artist, "duration": 200, "syncedLyrics": "[00:01.00]la", "plainLyrics": "la"}
        for index, (title, artist) in enumerate(rows, start=1)
    ]


def test_lrclib_client_caches_and_shares_between_metadata_and_lyrics(monkeypatch):
    recorder = _patch_http(monkeypatch, lambda request: httpx.Response(200, json=_lrclib_rows(("平凡之路", "朴树"))))
    client = LrclibClient()
    metadata = LrclibMetadataProvider(client=client)
    candidates = asyncio.run(metadata.lookup("朴树 平凡之路"))
    assert [(c.title, c.artist) for c in candidates] == [("平凡之路", "朴树")]

    lyrics = lp_module.LRCLibLyricsProvider(base_url=settings.lrclib_api_url, client=client)
    payload = asyncio.run(lyrics.fetch(InferredSong(title="平凡之路", artist="朴树", source="lrclib")))
    assert payload.is_synced
    assert payload.provider_details == {"lrclib_id": 1, "matched_title": "平凡之路", "matched_artist": "朴树"}
    # One request: the lyrics lookup's first query hit the metadata search cache and stopped early.
    assert len(recorder.requests) == 1
    assert recorder.requests[0].headers["user-agent"].startswith("DMKaraoke/")


def test_lrclib_client_honours_retry_after_for_every_caller(monkeypatch):
    recorder = _patch_http(monkeypatch, lambda request: httpx.Response(429, headers={"Retry-After": "30"}, json={}))
    client = LrclibClient()
    with pytest.raises(ProviderError) as excinfo:
        asyncio.run(client.search("q1"))
    assert excinfo.value.kind == RATE_LIMITED
    with pytest.raises(ProviderUnavailable):
        asyncio.run(client.search("q2"))
    lyrics = lp_module.LRCLibLyricsProvider(client=client)
    assert asyncio.run(lyrics.fetch(InferredSong(title="Song", artist="Artist", source="input"))) is None
    assert len(recorder.requests) == 1


def test_lrclib_client_sends_registered_app_headers_from_settings(monkeypatch):
    recorder = _patch_http(monkeypatch, lambda request: httpx.Response(200, json=[]))
    monkeypatch.setattr(settings, "lrclib_app_id", "app-123")
    monkeypatch.setattr(settings, "lrclib_api_key", "lrclib_sk_secret")
    client = LrclibClient()
    assert client.tier() == "api_key"
    asyncio.run(client.search("q"))
    headers = recorder.requests[0].headers
    assert headers["lrclib-app-id"] == "app-123"
    assert headers["lrclib-api-key"] == "lrclib_sk_secret"
    assert headers["user-agent"].startswith("DMKaraoke/")


def test_lrclib_client_tiers_raise_limits_only_with_credentials():
    anonymous = LrclibClient(app_id="", api_key="")
    app_only = LrclibClient(app_id="app-123", api_key="")
    keyed = LrclibClient(app_id="app-123", api_key="lrclib_sk_secret")
    assert [c.tier() for c in (anonymous, app_only, keyed)] == ["anonymous", "app_id", "api_key"]
    assert "Lrclib-App-Id" not in anonymous.headers() and "Lrclib-Api-Key" not in app_only.headers()
    # Documented: ~90/min identified, ~180/min with an App ID, ~6,000/min app-wide with a key.
    assert anonymous.bucket.rate * 60 < 90
    assert anonymous.bucket.rate < app_only.bucket.rate and app_only.bucket.rate * 60 < 180
    assert app_only.bucket.rate < keyed.bucket.rate and keyed.bucket.rate * 60 < 6000


def test_lrclib_client_falls_back_to_anonymous_on_rejected_credentials(monkeypatch, caplog):
    def handler(request):
        if "lrclib-api-key" in request.headers:
            return httpx.Response(401, json={"name": "InvalidApiKeyError", "statusCode": 401})
        return httpx.Response(200, json=_lrclib_rows(("Chandelier", "Sia")))

    recorder = _patch_http(monkeypatch, handler)
    client = LrclibClient(app_id="app-123", api_key="lrclib_sk_secret")
    with caplog.at_level(logging.WARNING):
        rows = asyncio.run(client.search("Sia Chandelier"))
    assert rows[0]["trackName"] == "Chandelier"
    assert client.tier() == "anonymous" and client.health.available()
    asyncio.run(client.search("Sia Elastic Heart"))
    assert [("lrclib-api-key" in r.headers) for r in recorder.requests] == [True, False, False]
    assert "lrclib_sk_secret" not in caplog.text and "app-123" not in caplog.text
    assert "rejected" in caplog.text


def test_lrclib_metadata_skips_when_no_token_but_lyrics_waits(monkeypatch):
    recorder = _patch_http(monkeypatch, lambda request: httpx.Response(200, json=[]))
    client = LrclibClient(rate_per_second=50.0, burst=1)
    asyncio.run(client.search("first"))
    assert LrclibMetadataProvider(client=client).unavailable_reason("second") == "rate_limit"
    with pytest.raises(ProviderUnavailable):
        asyncio.run(client.search("second", wait_seconds=0.0))
    asyncio.run(client.search("third", wait_seconds=1.0))
    assert len(recorder.requests) == 2


def test_lrclib_lyrics_stops_after_exact_match(monkeypatch):
    recorder = _patch_http(monkeypatch, lambda request: httpx.Response(200, json=_lrclib_rows(("Chandelier", "Sia"))))
    lyrics = lp_module.LRCLibLyricsProvider(client=LrclibClient())
    payload = asyncio.run(lyrics.fetch(InferredSong(title="Chandelier", artist="Sia", source="regex")))
    assert payload.provider_details["matched_artist"] == "Sia"
    assert [request.url.params["q"] for request in recorder.requests] == ["Sia Chandelier"]


def test_lrclib_lyrics_tries_more_queries_without_exact_match(monkeypatch):
    recorder = _patch_http(monkeypatch, lambda request: httpx.Response(200, json=_lrclib_rows(("Chandelier (Live)", "Sia"))))
    lyrics = lp_module.LRCLibLyricsProvider(client=LrclibClient())
    asyncio.run(lyrics.fetch(InferredSong(title="Chandelier", artist="Sia", source="regex")))
    assert [request.url.params["q"] for request in recorder.requests] == [
        "Sia Chandelier",
        "Chandelier",
        "Chandelier Sia",
    ]


def test_musixmatch_http_error_log_omits_token(monkeypatch, caplog):
    def handler(request):
        return httpx.Response(500, request=request)

    _patch_http(monkeypatch, handler)
    provider = lp_module.MusixmatchLyricsProvider(token="MXMSECRET", base_url="https://musixmatch.test/ws/1.1/macro.subtitles.get")
    with caplog.at_level(logging.WARNING):
        assert asyncio.run(provider.fetch(InferredSong(title="Song", artist="Artist", source="input"))) is None
    assert "MXMSECRET" not in caplog.text
    assert "HTTPStatusError status=500" in caplog.text



def test_lrclib_lyrics_ignores_entries_with_unrelated_titles(monkeypatch):
    # Searching "泥娃娃 腳步" returned another song by the uploader; it must not be used.
    _patch_http(monkeypatch, lambda request: httpx.Response(200, json=_lrclib_rows(("尊貴君王", "泥土音樂"))))
    lyrics = lp_module.LRCLibLyricsProvider(client=LrclibClient())
    assert asyncio.run(lyrics.fetch(InferredSong(title="腳步", artist="泥娃娃", source="regex"))) is None


def test_lrclib_lyrics_title_match_folds_traditional_and_simplified(monkeypatch):
    _patch_http(monkeypatch, lambda request: httpx.Response(200, json=_lrclib_rows(("脚步", "盛晓玫"))))
    lyrics = lp_module.LRCLibLyricsProvider(client=LrclibClient())
    payload = asyncio.run(lyrics.fetch(InferredSong(title="腳步", artist=None, source="input")))
    assert payload.provider_details["matched_title"] == "脚步"


def test_lrclib_lyrics_rejects_same_title_by_another_artist(monkeypatch):
    # Codex review: "Adele / Hello" must not return Lionel Richie's "Hello".
    _patch_http(monkeypatch, lambda request: httpx.Response(200, json=_lrclib_rows(("Hello", "Lionel Richie"))))
    lyrics = lp_module.LRCLibLyricsProvider(client=LrclibClient())
    assert asyncio.run(lyrics.fetch(InferredSong(title="Hello", artist="Adele", source="regex"))) is None


def test_lrclib_lyrics_allows_artist_names_in_other_scripts(monkeypatch):
    _patch_http(monkeypatch, lambda request: httpx.Response(200, json=_lrclib_rows(("烟花易冷", "周杰伦"))))
    lyrics = lp_module.LRCLibLyricsProvider(client=LrclibClient())
    assert asyncio.run(lyrics.fetch(InferredSong(title="烟花易冷", artist="Jay Chou", source="regex"))) is not None


def test_lrclib_lyrics_skips_rows_without_lyrics_before_early_stop(monkeypatch):
    empty = {"id": 9, "trackName": "Chandelier", "artistName": "Sia", "syncedLyrics": None, "plainLyrics": ""}
    calls = []

    def handler(request):
        calls.append(request.url.params["q"])
        if len(calls) == 1:
            return httpx.Response(200, json=[empty])
        return httpx.Response(200, json=_lrclib_rows(("Chandelier", "Sia")))

    _patch_http(monkeypatch, handler)
    lyrics = lp_module.LRCLibLyricsProvider(client=LrclibClient(rate_per_second=100.0))
    payload = asyncio.run(lyrics.fetch(InferredSong(title="Chandelier", artist="Sia", source="regex")))
    assert payload is not None and payload.provider_details["lrclib_id"] == 1
    assert len(calls) == 2


def test_lrclib_client_rechecks_cooldown_after_waiting(monkeypatch):
    statuses = iter([429])
    recorder = _patch_http(
        monkeypatch, lambda request: httpx.Response(next(statuses, 200), headers={"Retry-After": "60"}, json=[])
    )
    client = LrclibClient(rate_per_second=20.0, burst=1)

    async def run():
        first = asyncio.create_task(client.search("one", wait_seconds=1.0))
        second = asyncio.create_task(client.search("two", wait_seconds=1.0))
        return await asyncio.gather(first, second, return_exceptions=True)

    first, second = asyncio.run(run())
    assert isinstance(first, ProviderError) and first.kind == RATE_LIMITED
    # The waiting search must not be sent during Retry-After.
    assert isinstance(second, ProviderUnavailable)
    assert len(recorder.requests) == 1


def test_lrclib_metadata_skips_while_a_search_is_in_flight(monkeypatch):
    recorder = _Recorder(lambda request: httpx.Response(200, json=[]))
    real_client = httpx.AsyncClient

    class SlowTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            recorder.requests.append(request)
            await asyncio.sleep(0.05)
            return httpx.Response(200, json=[], request=request)

    monkeypatch.setattr(
        lyrics_types.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=SlowTransport(), **{k: v for k, v in kwargs.items() if k != "proxy"}),
    )
    client = LrclibClient(rate_per_second=100.0)

    async def run():
        lyrics_search = asyncio.create_task(client.search("lyrics", wait_seconds=2.0))
        await asyncio.sleep(0.01)
        with pytest.raises(ProviderUnavailable):
            await client.search("metadata", wait_seconds=0.0)
        await lyrics_search

    asyncio.run(run())
    assert [request.url.params["q"] for request in recorder.requests] == ["lyrics"]


def test_retry_after_longer_than_an_hour_is_honoured():
    from services.rate_limit import ProviderHealth

    health = ProviderHealth("x", rng=lambda: 0.0)
    assert health.record_error(ProviderError(RATE_LIMITED, status=429, retry_after=7200)) == 7200.0


def test_ytmusic_proxy_mapping(monkeypatch):
    from services.metadata_providers import ytmusic

    monkeypatch.setattr(settings, "ytdlp_proxy_url", "http://proxy:3128")
    assert ytmusic._requests_proxies() == {"http": "http://proxy:3128", "https": "http://proxy:3128"}
    monkeypatch.setattr(settings, "ytdlp_proxy_url", "socks5://proxy:1080")
    assert ytmusic._requests_proxies() is None
    monkeypatch.setattr(settings, "ytdlp_proxy_url", "")
    assert ytmusic._requests_proxies() is None
