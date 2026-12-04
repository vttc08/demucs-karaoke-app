from .common import *
from types import SimpleNamespace
from services.lyrics_resolver import provider_health


TTML_SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<tt xmlns="http://www.w3.org/ns/ttml" xmlns:itunes="http://music.apple.com/lyrics">
  <body>
    <div itunes:song-part="Verse">
      <p begin="00:00:15.053" end="00:00:20.562">
        <span begin="00:00:15.053" end="00:00:15.522">I </span>
        <span begin="00:00:15.522" end="00:00:16.021">know </span>
        <span begin="00:00:16.021" end="00:00:16.437">that </span>
        <span begin="00:00:16.437" end="00:00:16.704">the </span>
        <span begin="00:00:16.704" end="00:00:17.104">bar </span>
        <span begin="00:00:17.104" end="00:00:17.789">closes </span>
        <span begin="00:00:17.789" end="00:00:18.256">at </span>
        <span begin="00:00:18.256" end="00:00:20.562">11</span>
      </p>
    </div>
  </body>
</tt>
"""

TTML_PARAGRAPH_ONLY = """<?xml version="1.0" encoding="UTF-8"?>
<tt xmlns="http://www.w3.org/ns/ttml">
  <body>
    <p begin="00:00:01.000" end="00:00:03.000">Hello world</p>
  </body>
</tt>
"""

TTML_NESTED_BACKGROUND = """
<tt xmlns="http://www.w3.org/ns/ttml" xmlns:ttm="http://www.w3.org/ns/ttml#metadata">
  <body>
    <p begin="1:38.823" end="1:40.821">
      <span begin="1:38.823" end="1:38.972">And</span>
      <span begin="1:38.972" end="1:39.198">we</span>
      <span ttm:role="x-bg">
        <span begin="1:39.198" end="1:39.418">(Could</span>
        <span begin="1:39.418" end="1:39.608">we)</span>
      </span>
      <span begin="1:39.608" end="1:40.019">live</span>
      <span begin="1:40.019" end="1:40.821">happily</span>
    </p>
  </body>
</tt>
"""


def test_lyrics_service_default_provider_order_includes_netease_between_musixmatch_and_lrclib():
    """Default provider chain should keep NetEase between Musixmatch and LRCLib."""
    original_token = settings.musixmatch_token
    original_netease_enabled = settings.lyrics_provider_netease_enabled
    original_lrclib_enabled = settings.lyrics_provider_lrclib_enabled
    try:
        settings.musixmatch_token = "token123"
        settings.lyrics_provider_netease_enabled = True
        settings.lyrics_provider_lrclib_enabled = True
        service = LyricsService()
    finally:
        settings.musixmatch_token = original_token
        settings.lyrics_provider_netease_enabled = original_netease_enabled
        settings.lyrics_provider_lrclib_enabled = original_lrclib_enabled

    provider_names = [provider.name for provider in service.providers]
    assert provider_names == ["musixmatch", "netease", "lrclib"]

def test_lyrics_service_default_provider_order_respects_runtime_toggles():
    """Default provider list should honor runtime enable/disable toggles."""
    original_token = settings.musixmatch_token
    original_netease_enabled = settings.lyrics_provider_netease_enabled
    original_lrclib_enabled = settings.lyrics_provider_lrclib_enabled
    try:
        settings.musixmatch_token = "token123"
        settings.lyrics_provider_netease_enabled = False
        settings.lyrics_provider_lrclib_enabled = True
        service = LyricsService()
        provider_names = [provider.name for provider in service.providers]
    finally:
        settings.musixmatch_token = original_token
        settings.lyrics_provider_netease_enabled = original_netease_enabled
        settings.lyrics_provider_lrclib_enabled = original_lrclib_enabled

    assert provider_names == ["musixmatch", "lrclib"]

def test_lyrics_service_custom_provider_participates_in_fallback_pool(tmp_path):
    """Custom providers should join the fallback pool without changing built-in defaults."""
    original_token = settings.musixmatch_token
    original_netease_enabled = settings.lyrics_provider_netease_enabled
    original_lrclib_enabled = settings.lyrics_provider_lrclib_enabled
    original_custom_paths = settings.lyrics_provider_custom_paths
    provider_file = tmp_path / "hello_provider.py"
    provider_file.write_text(
        """
class LyricsProvider:
    name = "hello"

    async def fetch(self, inferred_song, **kwargs):
        return "Hello from custom lyrics"
""",
        encoding="utf-8",
    )
    try:
        settings.musixmatch_token = ""
        settings.lyrics_provider_netease_enabled = False
        settings.lyrics_provider_lrclib_enabled = False
        settings.lyrics_provider_custom_paths = str(provider_file)
        service = LyricsService()
        payload = asyncio.run(
            service.resolve_lyrics(title="Song Title", artist="Artist", infer=False)
        )
    finally:
        settings.musixmatch_token = original_token
        settings.lyrics_provider_netease_enabled = original_netease_enabled
        settings.lyrics_provider_lrclib_enabled = original_lrclib_enabled
        settings.lyrics_provider_custom_paths = original_custom_paths

    assert payload is not None
    assert payload.provider == "hello"
    assert payload.lyrics == "Hello from custom lyrics"
    assert payload.is_synced is False


def test_plain_string_fallback_normalizes_to_shared_lyrics_payload(tmp_path):
    """Fallback strings must use the public shared LyricsPayload contract."""
    from services import lyrics_types

    provider_file = tmp_path / "string_provider.py"
    provider_file.write_text(
        """
class LyricsProvider:
    name = "string-provider"

    async def fetch(self, inferred_song, **kwargs):
        return "[00:01.00]Shared payload regression"
""",
        encoding="utf-8",
    )
    original_token = settings.musixmatch_token
    original_netease_enabled = settings.lyrics_provider_netease_enabled
    original_lrclib_enabled = settings.lyrics_provider_lrclib_enabled
    original = settings.lyrics_provider_custom_paths
    try:
        settings.musixmatch_token = ""
        settings.lyrics_provider_netease_enabled = False
        settings.lyrics_provider_lrclib_enabled = False
        settings.lyrics_provider_custom_paths = str(provider_file)
        payload = asyncio.run(
            LyricsService().resolve_lyrics(title="Song Title", artist="Artist", infer=False)
        )
    finally:
        settings.musixmatch_token = original_token
        settings.lyrics_provider_netease_enabled = original_netease_enabled
        settings.lyrics_provider_lrclib_enabled = original_lrclib_enabled
        settings.lyrics_provider_custom_paths = original

    assert isinstance(payload, lyrics_types.LyricsPayload)
    assert payload.provider == "string-provider"
    assert payload.is_synced is True


def test_lyrics_service_skips_custom_provider_fetch_when_musixmatch_resolves(monkeypatch, tmp_path):
    """Musixmatch (the primary) short-circuits before any fallback provider is fetched."""
    from services import lyrics_types as shared_lyrics_types
    from services import lyrics_providers as lp_module

    provider_file = tmp_path / "never_called.py"
    provider_file.write_text(
        """
class LyricsProvider:
    name = "never-called"

    async def fetch(self, inferred_song, **kwargs):
        raise AssertionError("fallback provider should not run when Musixmatch resolves")
""",
        encoding="utf-8",
    )

    async def fake_musixmatch_fetch(self, inferred_song, **kwargs):
        return shared_lyrics_types.LyricsPayload(
            lyrics="[00:00.00]Hello",
            is_synced=True,
            provider="musixmatch",
            inferred_song=shared_lyrics_types.InferredSong(
                title=inferred_song.title,
                artist=inferred_song.artist,
                source=inferred_song.source,
            ),
            provider_score=120.0,
        )

    monkeypatch.setattr(settings, "musixmatch_token", "token123")
    monkeypatch.setattr(settings, "lyrics_provider_netease_enabled", False)
    monkeypatch.setattr(settings, "lyrics_provider_lrclib_enabled", False)
    monkeypatch.setattr(settings, "lyrics_provider_custom_paths", str(provider_file))
    monkeypatch.setattr(lp_module.MusixmatchLyricsProvider, "fetch", fake_musixmatch_fetch)

    payload = asyncio.run(LyricsService().resolve_lyrics(title="Song Title", artist="Artist", infer=False))

    assert payload is not None
    assert payload.provider == "musixmatch"
    assert payload.is_synced is True


def test_musixmatch_extracts_nested_isrc_and_accepts_ttml_upgrade(monkeypatch):
    from services import lyrics_providers as lp_module

    macro_calls = {
        "matcher.track.get": {
            "message": {
                "body": {
                    "track": {
                        "commontrack_isrcs": [["USUM72403305"]],
                        "track_isrc": "",
                    }
                }
            }
        }
    }
    assert lp_module.MusixmatchLyricsProvider._extract_isrc(macro_calls) == "USUM72403305"

    monkeypatch.setattr(settings, "lyrics_ttml_storage_url", "https://lyrics-storage.test")

    class FakeResponse:
        text = TTML_SAMPLE

        def raise_for_status(self):
            return None

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url):
            assert url == "https://lyrics-storage.test/USUM72403305.ttml"
            return FakeResponse()

    monkeypatch.setattr(lp_module.ls_module.httpx, "AsyncClient", lambda **_kwargs: FakeClient())
    provider = lp_module.MusixmatchLyricsProvider(token="token")
    upgraded = asyncio.run(provider._fetch_ttml("USUM72403305"))
    assert upgraded == TTML_SAMPLE.strip()


def test_musixmatch_ttml_failure_is_non_blocking(monkeypatch):
    from services import lyrics_providers as lp_module

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, _url):
            raise lp_module.ls_module.httpx.ConnectError("offline")

    monkeypatch.setattr(lp_module.ls_module.httpx, "AsyncClient", lambda **_kwargs: FakeClient())
    provider = lp_module.MusixmatchLyricsProvider(token="token")
    assert asyncio.run(provider._fetch_ttml("USUM72403305")) is None


@pytest.mark.parametrize(
    ("ttml_text", "has_upgrade"),
    [(TTML_SAMPLE, True), (TTML_NESTED_BACKGROUND, True), (TTML_PARAGRAPH_ONLY, False), (None, False)],
)
def test_musixmatch_fetch_returns_lrc_with_quality_checked_ttml_alternative(
    monkeypatch, ttml_text, has_upgrade
):
    from services import lyrics_providers as lp_module

    subtitle_body = json.dumps([{"time": {"minutes": 0, "seconds": 1, "hundredths": 0}, "text": "Hello"}])
    musixmatch_payload = {
        "message": {
            "body": {
                "macro_calls": {
                    "matcher.track.get": {
                        "message": {
                            "header": {"status_code": 200},
                            "body": {
                                "track": {
                                    "track_name": "Song",
                                    "artist_name": "Artist",
                                    "commontrack_isrcs": [["USUM72403305"]],
                                }
                            },
                        }
                    },
                    "track.subtitles.get": {
                        "message": {
                            "body": {
                                "subtitle_list": [{"subtitle": {"subtitle_body": subtitle_body}}]
                            }
                        }
                    },
                }
            }
        }
    }

    class FakeResponse:
        def __init__(self, payload=None, text=""):
            self._payload = payload
            self.text = text

        def json(self):
            return self._payload

        def raise_for_status(self):
            return None

    ttml_requests = []

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, **_kwargs):
            if url.endswith(".ttml"):
                ttml_requests.append(url)
                if ttml_text is None:
                    raise lp_module.ls_module.httpx.ReadTimeout("storage timeout")
                return FakeResponse(text=ttml_text)
            return FakeResponse(payload=musixmatch_payload)

    monkeypatch.setattr(settings, "lyrics_ttml_storage_url", "https://lyrics-storage.test")
    monkeypatch.setattr(lp_module.ls_module.httpx, "AsyncClient", FakeClient)
    provider = lp_module.MusixmatchLyricsProvider(token="token", base_url="https://musixmatch.test")
    payload = asyncio.run(
        provider.fetch(lp_module.ls_module.InferredSong(title="Song", artist="Artist", source="input"))
    )

    assert payload is not None
    assert payload.lyrics == "[00:01.00]Hello"
    assert bool(payload.alternatives) is has_upgrade
    ttml_requests.clear()
    service = LyricsService(providers=[provider])
    payload = asyncio.run(service.resolve_lyrics(title="Song", artist="Artist", infer=False))
    assert ttml_requests == ["https://lyrics-storage.test/USUM72403305.ttml"]
    assert payload.lyrics == "[00:01.00]Hello"
    assert bool(payload.alternatives) is has_upgrade
    assert provider_health("musixmatch").available()
    if has_upgrade:
        assert payload.alternatives[0].format == "ttml"


def test_musixmatch_fetch_rejects_unrelated_macro_result(monkeypatch):
    from services import lyrics_providers as lp_module

    musixmatch_payload = {
        "message": {
            "body": {
                "macro_calls": {
                    "matcher.track.get": {
                        "message": {
                            "header": {"status_code": 200},
                            "body": {
                                "track": {
                                    "track_name": "NOKIA",
                                    "artist_name": "Drake",
                                }
                            },
                        }
                    },
                    "track.lyrics.get": {
                        "message": {
                            "body": {
                                "lyrics": {
                                    "lyrics_body": "Unrelated lyrics",
                                    "restricted": False,
                                }
                            }
                        }
                    },
                }
            }
        }
    }

    class FakeResponse:
        def json(self):
            return musixmatch_payload

        def raise_for_status(self):
            return None

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr(lp_module.ls_module.httpx, "AsyncClient", FakeClient)
    provider = lp_module.MusixmatchLyricsProvider(
        token="token",
        base_url="https://musixmatch.test",
    )

    payload = asyncio.run(
        provider.fetch(
            lp_module.ls_module.InferredSong(
                title="Sailor Song",
                artist="Gigi Perez",
                source="lastfm",
            )
        )
    )

    assert payload is None


def test_musixmatch_refreshes_incompatible_token_and_uses_mobile_contract(monkeypatch):
    from services import lyrics_providers as lp_module

    token_payload = {
        "message": {
            "header": {"status_code": 200},
            "body": {"user_token": "fresh-mobile-token"},
        }
    }
    unauthorized_payload = {
        "message": {
            "header": {"status_code": 401},
            "body": {},
        }
    }
    lyrics_payload = {
        "message": {
            "header": {"status_code": 200},
            "body": {
                "macro_calls": {
                    "matcher.track.get": {
                        "message": {
                            "header": {"status_code": 200},
                            "body": {
                                "track": {
                                    "track_name": "Sailor Song",
                                    "artist_name": "Gigi Perez",
                                }
                            },
                        }
                    },
                    "track.lyrics.get": {
                        "message": {
                            "body": {
                                "lyrics": {
                                    "lyrics_body": "Correct lyrics",
                                    "restricted": False,
                                }
                            }
                        }
                    },
                }
            },
        }
    }
    calls = []

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload

        def json(self):
            return self.payload

        def raise_for_status(self):
            return None

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, *, params, headers):
            calls.append((url, params, headers))
            if url.endswith("/token.get"):
                return FakeResponse(token_payload)
            if params["usertoken"] == "desktop-token":
                return FakeResponse(unauthorized_payload)
            return FakeResponse(lyrics_payload)

    monkeypatch.setattr(lp_module.ls_module.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(lp_module.MusixmatchLyricsProvider, "_cached_mobile_token", None)
    monkeypatch.setattr(lp_module.MusixmatchLyricsProvider, "_cached_mobile_token_source", None)
    provider = lp_module.MusixmatchLyricsProvider(token="desktop-token")

    payload = asyncio.run(
        provider.fetch(
            lp_module.ls_module.InferredSong(
                title="Sailor Song",
                artist="Gigi Perez",
                source="lastfm",
            )
        )
    )

    assert payload is not None
    assert payload.lyrics == "Correct lyrics"
    assert len(calls) == 3
    assert calls[0][0] == lp_module._MUSIXMATCH_BASE_URL
    assert calls[0][1]["app_id"] == "mac-ios-v2.0"
    assert calls[0][1]["subtitle_format"] == "mxm"
    assert calls[0][1]["q_track"] == "Sailor Song"
    assert calls[0][1]["q_artist"] == "Gigi Perez"
    assert calls[0][2]["Host"] == "apic-appmobile.musixmatch.com"
    assert calls[0][2]["X-Cookie"] == "x-mxm-token-guid="
    assert calls[1][0].endswith("/token.get")
    assert calls[2][1]["usertoken"] == "fresh-mobile-token"

    second_provider = lp_module.MusixmatchLyricsProvider(token="desktop-token")
    second_payload = asyncio.run(
        second_provider.fetch(
            lp_module.ls_module.InferredSong(
                title="Sailor Song",
                artist="Gigi Perez",
                source="lastfm",
            )
        )
    )

    assert second_payload is not None
    assert len(calls) == 4
    assert calls[3][1]["usertoken"] == "fresh-mobile-token"


@pytest.mark.parametrize(
    ("returned_title", "returned_artist"),
    [
        ("Sailor Song (Acoustic Version)", "Gigi Perez feat. Another Artist"),
        ("Nothing Else Matters - Remastered 2021", "Metallica"),
        ("Try", "P!nk"),
        ("月亮惹的祸", "張宇 Phil Chang"),
        ("Coming Home", "Diddy"),
    ],
)
def test_musixmatch_match_confidence_accepts_common_metadata_variants(
    returned_title,
    returned_artist,
):
    from services import lyrics_providers as lp_module

    requested_title = {
        "Sailor Song (Acoustic Version)": "Sailor Song",
        "Nothing Else Matters - Remastered 2021": "Nothing Else Matters",
        "Try": "Try",
        "月亮惹的祸": "月亮惹的祸",
        "Coming Home": "Coming Home",
    }[returned_title]
    requested_artist = {
        "Gigi Perez feat. Another Artist": "Gigi Perez",
        "Metallica": "Metallica",
        "P!nk": "Pink",
        "張宇 Phil Chang": "Phil Chang",
        "Diddy": "Sean Combs",
    }[returned_artist]
    requested = lp_module.ls_module.InferredSong(
        title=requested_title,
        artist=requested_artist,
        source="lastfm",
    )
    returned = lp_module.ls_module.InferredSong(
        title=returned_title,
        artist=returned_artist,
        source="lastfm",
    )

    is_match, _title_similarity, _artist_similarity = (
        lp_module.MusixmatchLyricsProvider._match_confidence(requested, returned)
    )

    assert is_match is True


def test_netease_provider_prefers_cjk_candidate_and_rejects_low_confidence():
    """Candidate selector should avoid unrelated songs and pick CJK-near matches."""
    from services import lyrics_providers as lp_module
    from services import lyrics_service as ls_module

    inferred = ls_module.InferredSong(
        title="月亮惹的禍 Troubled By The Moon",
        artist="張宇 Phil Chang",
        source="lastfm",
    )

    unrelated = lp_module._NeteaseSongCandidate(
        song_id=2051231725,
        title="Üher",
        artists=["NaraBara"],
        album="Other",
        duration_ms=180000,
    )
    expected = lp_module._NeteaseSongCandidate(
        song_id=190526,
        title="月亮惹的祸",
        artists=["张宇"],
        album="月亮 太阳",
        duration_ms=262466,
    )

    selected = lp_module.NeteaseLyricsProvider._select_best_candidate(
        [unrelated, expected], inferred
    )
    assert selected is not None
    assert selected.song_id == 190526

    low_conf_only = lp_module.NeteaseLyricsProvider._select_best_candidate([unrelated], inferred)
    assert low_conf_only is None

def test_lyrics_service_parse():
    """Test lyrics parsing."""
    service = LyricsService()
    lyrics = "Line 1\nLine 2\n\nLine 3\n"

    lines = service.parse_lyrics_to_lines(lyrics)

    assert len(lines) == 3
    assert lines[0] == "Line 1"
    assert lines[1] == "Line 2"
    assert lines[2] == "Line 3"

def test_lyrics_service_parse_lrc_to_cues_with_offset_and_multi_timestamps():
    """LRC parser should support offsets and multiple timestamps per line."""
    service = LyricsService()
    lyrics = "\n".join(
        [
            "[offset:500]",
            "[00:00.00][00:02.00]Hello line",
            "[00:04.50]Next line",
        ]
    )

    cues = service.parse_lrc_to_cues(lyrics)

    assert cues == [
        {"time": 0.5, "text": "Hello line"},
        {"time": 2.5, "text": "Hello line"},
        {"time": 5.0, "text": "Next line"},
    ]

def test_lyrics_service_parse_json_to_cues_normalizes_shape():
    """JSON parser should accept alternate time/text keys and sort cues."""
    service = LyricsService()
    payload = """
    {
        "cues": [
            {"start": 5.2, "line": "Later line"},
            {"time": 1.0, "text": "First line"},
            {"timestamp": 3.4, "lyric": "Middle line"}
        ]
    }
    """

    cues = service.parse_json_to_cues(payload)

    assert cues == [
        {"time": 1.0, "text": "First line"},
        {"time": 3.4, "text": "Middle line"},
        {"time": 5.2, "text": "Later line"},
    ]

def test_lyrics_service_parse_json_to_cues_accepts_aligned_segments():
    """JSON parser should normalize WhisperX-style aligned segments into line cues."""
    service = LyricsService()
    payload = json.dumps(
        {
            "segments": [
                {
                    "start": 2.5,
                    "end": 4.0,
                    "text": "Hello world",
                    "words": [
                        {"word": "Hello", "start": 2.5, "end": 3.0},
                        {"word": "world", "start": 3.0, "end": 4.0},
                    ],
                },
                {
                    "start": 5.25,
                    "end": 6.25,
                    "words": [
                        {"word": "Second", "start": 5.25, "end": 5.75},
                        {"word": "line", "start": 5.75, "end": 6.25},
                    ],
                },
            ]
        }
    )

    cues = service.parse_json_to_cues(payload)

    assert cues == [
        {
            "time": 2.5,
            "end": 4.0,
            "text": "Hello world",
            "words": [
                {"word": "Hello", "start": 2.5, "end": 3.0},
                {"word": "world", "start": 3.0, "end": 4.0},
            ],
        },
        {
            "time": 5.25,
            "end": 6.25,
            "text": "Second line",
            "words": [
                {"word": "Second", "start": 5.25, "end": 5.75},
                {"word": "line", "start": 5.75, "end": 6.25},
            ],
        },
    ]


def test_lyrics_service_loads_ttml_sidecar_as_synced_cues(tmp_path):
    """TTML sidecars should load as synced lyrics payloads."""
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        (settings.media_path / "song.ttml").write_text(TTML_SAMPLE, encoding="utf-8")

        service = LyricsService()
        payload = service.load_lyrics_payload_from_media_url("/media/song.ttml")

        assert payload["source_format"] == "ttml"
        assert payload["is_synced"] is True
        assert payload["cues"][0]["text"] == "I know that the bar closes at 11"
        format_name, cues = service.load_cues_from_media_url("/media/song.ttml")
        assert format_name == "ttml"
        assert cues[0]["text"] == "I know that the bar closes at 11"
    finally:
        settings.media_path = original_media

def test_lyrics_service_parse_json_to_cues_ignores_invalid_aligned_words():
    """JSON parser should keep line cues when nested word timing is unusable."""
    service = LyricsService()
    payload = json.dumps(
        [
            {
                "start": 1.0,
                "text": "Keep this line",
                "words": [
                    {"word": "Keep", "start": 1.0, "end": 1.2},
                    {"word": "missing end", "start": 1.0},
                    {"word": "backwards", "start": 2.0, "end": 1.5},
                    {"word": "", "start": 1.0, "end": 1.5},
                ],
            }
        ]
    )

    assert service.parse_json_to_cues(payload) == [
        {"time": 1.0, "text": "Keep this line"}
    ]

def test_chinese_lyrics_service_simplifies_and_adds_pinyin():
    """Chinese lyrics transformer should simplify Traditional Chinese and preserve mixed text."""
    service = ChineseLyricsService()

    items = service.transform_lines(
        [
            "繁體中文",
            "Hello 世界",
            "No Chinese here",
        ],
        include_pinyin=True,
    )

    assert items[0]["simplified"] == "繁体中文"
    assert items[0]["has_chinese"] is True
    assert items[0]["pinyin"] == "fan ti zhong wen"
    assert items[1]["simplified"] == "Hello 世界"
    assert items[1]["pinyin"] == "Hello shi jie"
    assert items[2]["simplified"] == "No Chinese here"
    assert items[2]["pinyin"] is None
