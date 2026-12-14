"""Word-timed provider shapes: YRC, richsync, KRC, LyricsPlus, and duration handling."""
import base64
import json
import zlib

import httpx
import pytest

from config import settings
from services import lyricsfile_parser
from services.lyrics_provider_config import build_provider_plan
from services.lyrics_providers import (
    BetterLyricsProvider,
    BiniLyricsProvider,
    KugouLyricsProvider,
    LyricsPlusProvider,
    MusixmatchLyricsProvider,
    NeteaseLyricsProvider,
    builtin_lyrics_providers,
)
from services.lyrics_providers.kugou import _KRC_KEY, decode_krc, parse_krc, strip_leading_credits
from services.lyrics_types import InferredSong
from services.lyricsfile_builder import TimedLine, TimedWord, clean_lines, lines_to_lrc, word_alternative
from services.timed_lyrics_formats import to_canonical_json
from services.ttml_parser import ttml_to_lrc

TTML = ('<tt><body dur="3:00"><div><p begin="0:01" end="0:03">'
        '<span begin="1s" end="2s">你</span><span begin="2s" end="3s">好</span>'
        '</p></div></body></tt>')


def mock_http(monkeypatch, handler):
    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(
        **kwargs, transport=httpx.MockTransport(handler)))


def canonical_words(alternative):
    segments = json.loads(to_canonical_json(alternative.lyrics, alternative.format))["segments"]
    return [[word["word"] for word in segment["words"]] for segment in segments]


# --- Shared Lyricsfile builder -------------------------------------------------

def test_builder_merges_spacing_chunks_and_verifies_word_timing():
    lines = clean_lines([
        TimedLine(1000, (TimedWord("Hello", 1000, 1400), TimedWord(" ", 1400, 1450), TimedWord("world", 1450, 2000))),
        TimedLine(500, (TimedWord("你", 500, 700), TimedWord("好", 700, 900))),
        TimedLine(3000, ()),
    ])
    assert [line.text for line in lines] == ["你好", "Hello world"]
    assert lines_to_lrc(lines) == "[00:00.50]你好\n[00:01.00]Hello world"
    alternative = word_alternative(lines, provider="test", title="Song", artist="Artist")
    assert alternative.format == "lyricsfile"
    assert lyricsfile_parser.has_word_level_timing(alternative.lyrics)
    assert canonical_words(alternative) == [["你", "好"], ["Hello", "world"]]


def test_builder_refuses_line_only_timing():
    lines = [TimedLine(0, (TimedWord("whole line", 0, 900),)), TimedLine(1000, (TimedWord("next", 1000, 1500),))]
    assert word_alternative(lines, provider="test", title="Song", artist=None) is None


# --- NetEase YRC -----------------------------------------------------------------

def test_netease_yrc_skips_credit_json_and_keeps_parentheses_in_text():
    yrc = "\n".join([
        '{"t":0,"c":[{"tx":"作词: "},{"tx":"某人"}]}',
        "[26180,3050](26180,260,0)曾(26440,210,0)经(26650,2580,0)梦",
        "[30000,2000](30000,500,0)(Oh) (30500,1500,0)yeah",
    ])
    lines = NeteaseLyricsProvider._parse_yrc(yrc)
    assert [line.text for line in lines] == ["曾经梦", "(Oh) yeah"]
    assert lines[0].words[1] == TimedWord("经", 26440, 26650)
    assert lines[0].end_ms == 29230


@pytest.mark.asyncio
async def test_netease_attaches_yrc_alternative(monkeypatch):
    provider = NeteaseLyricsProvider()

    async def search(song):
        from services.lyrics_providers import _NeteaseSongCandidate
        return [_NeteaseSongCandidate(1, "曾经", ["歌手"], "", 0)], {"selected_score": 200.0}

    async def lyrics(song_id):
        return {"code": 200, "lrc": {"lyric": "[00:26.18]曾经梦"},
                "yrc": {"lyric": "[26180,3050](26180,260,0)曾(26440,210,0)经(26650,2580,0)梦"}}

    monkeypatch.setattr(provider, "_search_candidates", search)
    monkeypatch.setattr(provider, "_select_best_candidate", lambda candidates, song: candidates[0])
    monkeypatch.setattr(provider, "_request_lyrics", lyrics)
    result = await provider.fetch(InferredSong("曾经", "歌手", "input"))
    assert result.lyrics == "[00:26.18]曾经梦"
    assert canonical_words(result.alternatives[0]) == [["曾", "经", "梦"]]


# --- Musixmatch richsync --------------------------------------------------------------

def richsync_calls(rows):
    return {"track.richsync.get": {"message": {"body": {"richsync": {"richsync_body": json.dumps(rows)}}}}}


RICHSYNC = [{"ts": 8.456, "te": 11.746, "x": "I can be tough", "l": [
    {"c": "I", "o": 0}, {"c": " ", "o": 0.133}, {"c": "can", "o": 0.267}, {"c": " ", "o": 0.384},
    {"c": "be", "o": 0.424}, {"c": " ", "o": 0.558}, {"c": "tough", "o": 0.682}]}]


def test_musixmatch_richsync_becomes_lyricsfile():
    song = InferredSong("Wish You Were Here", "Avril Lavigne", "input")
    alternative = MusixmatchLyricsProvider._richsync_alternative(
        richsync_calls(RICHSYNC), "[00:08.45]I can be tough", song)
    segments = json.loads(to_canonical_json(alternative.lyrics, "lyricsfile"))["segments"]
    assert segments[0]["text"] == "I can be tough"
    assert segments[0]["words"][0] == {"word": "I", "start": 8.456, "end": 8.589}
    assert segments[0]["words"][-1] == {"word": "tough", "start": 9.138, "end": 11.746}


@pytest.mark.parametrize("calls", [
    richsync_calls(RICHSYNC[:0]),
    {"track.richsync.get": {"message": {"body": {"richsync": {"richsync_body": "{not json"}}}}},
    richsync_calls([{"ts": "bad", "te": 1, "l": [{"c": "x", "o": 0}]}]),
    {},
])
def test_musixmatch_richsync_malformed_costs_only_the_upgrade(calls):
    song = InferredSong("Song", "Artist", "input")
    assert MusixmatchLyricsProvider._richsync_alternative(calls, "[00:08.45]I can be tough", song) is None


def test_musixmatch_richsync_must_agree_with_subtitles():
    song = InferredSong("Song", "Artist", "input")
    assert MusixmatchLyricsProvider._richsync_alternative(
        richsync_calls(RICHSYNC), "[00:08.45]Completely different words here", song) is None


def test_musixmatch_matches_traditional_and_simplified_chinese():
    requested = InferredSong("大约在冬季", "齐秦", "input")
    returned = InferredSong("大約在冬季", "齊秦", "input")
    assert MusixmatchLyricsProvider._match_confidence(requested, returned)[0] is True


# --- KuGou KRC ---------------------------------------------------------------

KRC_CREDITS = (
    "[21,1060]<0,150,0>忘<150,140,0>情<290,140,0>水 <430,120,0>- <550,180,0>刘<730,160,0>德<890,170,0>华\n"
    "[1291,950]<0,180,0>词<180,180,0>：<360,180,0>李<540,200,0>安<740,210,0>修\n"
)
KRC_TEXT = "[ti:忘情水]\n[ar:刘德华]\n[26180,2500]<0,160,0>曾<160,320,0>经<480,2020,0>梦\n[30000,1000]<0,400,0>Hello <400,600,0>world"


def encode_krc(text):
    packed = zlib.compress(text.encode("utf-8"))
    return base64.b64encode(b"krc1" + bytes(byte ^ _KRC_KEY[i % 16] for i, byte in enumerate(packed))).decode()


def test_krc_decode_and_relative_offsets():
    assert decode_krc(encode_krc(KRC_TEXT)) == KRC_TEXT
    assert decode_krc("not base64!") is None
    assert decode_krc(base64.b64encode(b"nope").decode()) is None
    lines = parse_krc(KRC_TEXT)
    assert [line.text for line in lines] == ["曾经梦", "Hello world"]
    assert lines[0].words[1] == TimedWord("经", 26340, 26660)


@pytest.mark.asyncio
async def test_kugou_picks_matching_candidate_and_returns_word_alternative(monkeypatch):
    monkeypatch.setattr(settings, "kugou_lyrics_api_url", "https://kugou.test")
    good = {"id": "3", "accesskey": "k3", "song": "忘情水", "singer": "劉德華", "duration": 264000}

    def respond(request):
        assert request.url.host == "kugou.test"
        if request.url.path == "/search":
            assert request.url.params["keyword"] == "刘德华 - 忘情水"
            assert request.url.params["duration"] == "298000"
            return httpx.Response(200, json={"candidates": [
                dict(good, id="1", singer="Someone Else"),
                dict(good, id="2", duration=360000),  # longer than the media: live version
                good,
            ]})
        assert request.url.path == "/download" and request.url.params["id"] == "3"
        krc = KRC_TEXT.replace("[26180", KRC_CREDITS + "[26180")
        return httpx.Response(200, json={"status": 200, "content": encode_krc(krc)})

    mock_http(monkeypatch, respond)
    result = await KugouLyricsProvider().fetch(InferredSong("忘情水", "刘德华", "input", 298))
    assert result.lyrics == "[00:26.18]曾经梦\n[00:30.00]Hello world"
    assert result.provider_details["kugou_id"] == "3"
    assert canonical_words(result.alternatives[0]) == [["曾", "经", "梦"], ["Hello", "world"]]


def _krc_line(start, text):
    return f"[{start},500]<0,500,0>{text}"


def test_kugou_strips_only_leading_heading_credits_and_notice():
    krc = "\n".join([
        _krc_line(0, "陈慧娴 - 千千阕歌"),  # variant character; the singer side still matches
        _krc_line(1000, "作词：林振强"),
        _krc_line(2000, "Lyrics by：Someone"),
        _krc_line(3000, "OP：飒娱"),
        _krc_line(4000, "【未经许可，不得翻唱或使用】"),
        _krc_line(5000, "千千阙歌"),  # the title sung later is a lyric
        _krc_line(6000, "Composed by：kept"),  # credits after the lyrics start are kept
    ])
    lines = strip_leading_credits(parse_krc(krc), titles=("千千阙歌",), artists=("陈慧娴",))
    assert [line.text for line in lines] == ["千千阙歌", "Composed by：kept"]


def test_kugou_heading_must_open_the_file_and_keeps_title_lyrics():
    beat_it = "\n".join([_krc_line(0, "Beat It (Single Version)"), _krc_line(38840, "They told him")])
    assert [line.text for line in strip_leading_credits(
        parse_krc(beat_it), titles=("Beat It",), artists=("Michael Jackson",)
    )] == ["They told him"]
    wide_awake = "\n".join([_krc_line(680, "I'm wide awake"), _krc_line(6520, "Wide Awake")])
    assert [line.text for line in strip_leading_credits(
        parse_krc(wide_awake), titles=("Wide Awake",), artists=("Katy Perry",)
    )] == ["I'm wide awake", "Wide Awake"]
    only_credits = parse_krc(_krc_line(0, "作曲：someone"))
    assert strip_leading_credits(only_credits, titles=("x",), artists=()) == only_credits


@pytest.mark.asyncio
async def test_kugou_clean_miss_without_matching_candidate(monkeypatch):
    requests = []

    def respond(request):
        requests.append(request.url.path)
        return httpx.Response(200, json={"candidates": [{"id": "1", "accesskey": "k", "song": "Other", "singer": "A"}]})

    mock_http(monkeypatch, respond)
    assert await KugouLyricsProvider().fetch(InferredSong("Song", "A", "input")) is None
    assert requests == ["/search"]


# --- LyricsPlus ---------------------------------------------------------------

LYRICSPLUS_WORD = {"type": "Word", "metadata": {"title": "Beat It", "source": "Apple"}, "lyrics": [
    {"time": 41450, "duration": 2000, "text": "Don't wanna", "syllabus": [
        {"time": 41450, "duration": 400, "text": "Don't "}, {"time": 41850, "duration": 600, "text": "wanna"},
        {"time": 42000, "duration": 300, "text": "(ooh)", "isBackground": True}]},
    {"time": 44000, "duration": 1000, "text": "see", "syllabus": [{"time": 44000, "duration": 1000, "text": "see"}]},
]}


@pytest.mark.asyncio
async def test_lyricsplus_word_rows_and_music_video_retry(monkeypatch):
    monkeypatch.setattr(settings, "lyricsplus_api_url", "https://plus.test/")
    seen = []

    def respond(request):
        seen.append(dict(request.url.params))
        assert request.url.path == "/v2/lyrics/get"
        if "duration" in request.url.params:
            return httpx.Response(404, json={"error": {"status": 404}})
        return httpx.Response(200, json=LYRICSPLUS_WORD)

    mock_http(monkeypatch, respond)
    result = await LyricsPlusProvider().fetch(InferredSong("Beat It", "Michael Jackson", "input", 298))
    assert [params.get("duration") for params in seen] == ["298", None]
    assert result.lyrics == "[00:41.45]Don't wanna\n[00:44.00]see"
    assert result.provider_details == {"upstream_source": "Apple"}
    assert canonical_words(result.alternatives[0]) == [["Don't", "wanna"], ["see"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("body,expected_lines,has_alternative", [
    (dict(LYRICSPLUS_WORD, type="Line"), 2, False),
    (dict(LYRICSPLUS_WORD, metadata={"title": "Thriller"}), None, False),
    ({"error": "nope"}, None, False),
])
async def test_lyricsplus_line_only_mismatch_and_garbage(monkeypatch, body, expected_lines, has_alternative):
    mock_http(monkeypatch, lambda request: httpx.Response(200, json=body))
    result = await LyricsPlusProvider().fetch(InferredSong("Beat It", "Michael Jackson", "input"))
    if expected_lines is None:
        assert result is None
    else:
        assert len(result.lyrics.splitlines()) == expected_lines
        assert bool(result.alternatives) is has_alternative


# --- Media duration is an upper bound ----------------------------------------------

def test_ttml_base_accepts_recording_shorter_than_media_only():
    assert ttml_to_lrc(TTML, duration=225) == "[00:01.00]你好"  # music video, 45s longer
    assert ttml_to_lrc(TTML, duration=150) == ""  # recording longer than the media


@pytest.mark.asyncio
async def test_betterlyrics_retries_without_duration_for_music_videos(monkeypatch):
    seen = []

    def respond(request):
        seen.append(request.url.params.get("d"))
        if request.url.params.get("d"):
            return httpx.Response(404, json={"error": "no tracks within 2000ms of duration"})
        return httpx.Response(200, json={"ttml": TTML})

    mock_http(monkeypatch, respond)
    result = await BetterLyricsProvider().fetch(InferredSong("Song", "Artist", "input", 225))
    assert seen == ["225", None]
    assert result.lyrics == "[00:01.00]你好"


@pytest.mark.asyncio
async def test_binilyrics_accepts_unambiguous_shorter_recording_for_music_video(monkeypatch):
    monkeypatch.setattr(settings, "binilyrics_api_url", "https://instance.test/api/v1")
    row = dict(track_name="Song", artist_name="Artist", duration=180, isrc="USABC1200001", lyricsUrl="/s/a.ttml")

    def respond(request):
        if request.url.path == "/api/v1":
            return httpx.Response(200, json={"results": [row, dict(row, duration=400, lyricsUrl="/s/live.ttml")]})
        assert request.url.path == "/s/a.ttml"
        return httpx.Response(200, text=TTML)

    mock_http(monkeypatch, respond)
    result = await BiniLyricsProvider().fetch(InferredSong("Song", "Artist", "input", 225))
    assert result.isrc == "USABC1200001"


# --- Provider plan -------------------------------------------------------------

def test_new_providers_are_opt_in(monkeypatch):
    monkeypatch.setattr(settings, "lyrics_provider_order", "")
    monkeypatch.setattr(settings, "lyrics_provider_kugou_enabled", False)
    monkeypatch.setattr(settings, "lyrics_provider_lyricsplus_enabled", True)
    entries = {entry.name: entry.enabled for entry in build_provider_plan(builtin_lyrics_providers(), []).entries}
    assert entries["kugou"] is False and entries["lyricsplus"] is True
