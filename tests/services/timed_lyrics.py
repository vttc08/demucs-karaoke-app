"""Lyricsfile parser, timed-format registry, and lyrics upgrade tests."""
import asyncio
import json

import pytest

from config import settings
from services import lyricsfile_parser, timed_lyrics_formats
from services.lyrics_types import InferredSong, LyricsAlternative, LyricsPayload
from tests.services.lyrics_service import TTML_PARAGRAPH_ONLY, TTML_SAMPLE

LYRICSFILE_SAMPLE = """version: '1.0'

metadata:
  title: 'Example Song'
  artist: 'Example Artist'
  language: 'en'
  instrumental: false

lines:
  - text: 'Hello world'
    start_ms: 1200
    end_ms: 2800
    words:
      - text: 'Hello '
        start_ms: 1200
        end_ms: 1900
      - text: 'world'
        start_ms: 1900
        end_ms: 2800
  - text: 'Second line'
    start_ms: 3000
    words:
      - text: 'Second '
        start_ms: 3000
      - text: 'line'
        start_ms: 3400

plain: |
  Hello world
  Second line
"""

LYRICSFILE_LINES_ONLY = """version: '1.0'
metadata:
  title: 'Example Song'
  artist: 'Example Artist'
lines:
  - text: 'Hello world'
    start_ms: 1200
    end_ms: 2800
"""


def _song() -> InferredSong:
    return InferredSong(title="Song", artist="Artist", source="input")


def test_lyricsfile_parser_converts_ms_to_whisperx_segments():
    segments = lyricsfile_parser.parse_lyricsfile_to_whisperx_segments(LYRICSFILE_SAMPLE)

    assert segments[0] == {
        "start": 1.2,
        "end": 2.8,
        "text": "Hello world",
        "words": [
            {"word": "Hello", "start": 1.2, "end": 1.9},
            {"word": "world", "start": 1.9, "end": 2.8},
        ],
    }
    # Missing end_ms falls back to the next word start, then the last word.
    assert segments[1]["words"] == [
        {"word": "Second", "start": 3.0, "end": 3.4},
        {"word": "line", "start": 3.4, "end": 3.4},
    ]
    assert segments[1]["end"] == 3.4


@pytest.mark.parametrize(
    "text",
    [
        "",
        "not: [valid",
        "- just\n- a list\n",
        "version: '2.0'\nmetadata: {title: a, artist: b}\n",
        "version: '1.0'\n",
        "[00:01.00]LRC line",
        json.dumps({"segments": []}),
    ],
)
def test_lyricsfile_parser_rejects_invalid_documents(text):
    assert lyricsfile_parser.is_valid_lyricsfile(text) is False
    with pytest.raises(lyricsfile_parser.LyricsfileParseError):
        lyricsfile_parser.parse_lyricsfile_to_whisperx_segments(text)


def test_lyricsfile_word_timing_requires_words_on_every_line():
    assert lyricsfile_parser.has_word_level_timing(LYRICSFILE_SAMPLE) is True
    assert lyricsfile_parser.has_word_level_timing(LYRICSFILE_LINES_ONLY) is False
    # Line-only documents are still importable as line-timed cues.
    segments = lyricsfile_parser.parse_lyricsfile_to_whisperx_segments(LYRICSFILE_LINES_ONLY)
    assert segments[0]["words"] == [{"word": "Hello world", "start": 1.2, "end": 2.8}]


def test_timed_format_detection_distinguishes_ttml_and_lyricsfile():
    assert timed_lyrics_formats.detect_format(TTML_SAMPLE).name == "ttml"
    assert timed_lyrics_formats.detect_format(LYRICSFILE_SAMPLE).name == "lyricsfile"
    assert timed_lyrics_formats.detect_format("[00:01.00]Hello") is None
    assert timed_lyrics_formats.detect_format("plain words") is None
    assert timed_lyrics_formats.get_format("XML").name == "ttml"
    assert timed_lyrics_formats.get_format("yaml").name == "lyricsfile"


def test_timed_format_canonical_json_round_trip():
    canonical = timed_lyrics_formats.to_canonical_json(LYRICSFILE_SAMPLE, "lyricsfile")
    assert json.loads(canonical)["segments"][0]["text"] == "Hello world"
    assert timed_lyrics_formats.to_canonical_json("[00:01.00]Hello", "lrc") is None
    with pytest.raises(ValueError, match="TTML lyrics must be valid XML"):
        timed_lyrics_formats.to_canonical_json("not xml", "ttml")
    with pytest.raises(ValueError, match="Lyricsfile"):
        timed_lyrics_formats.to_canonical_json("not: [yaml", "lyricsfile")


def test_validate_alternatives_keeps_word_synced_and_drops_unusable():
    alternatives = (
        LyricsAlternative(lyrics=TTML_SAMPLE, format="ttml", provider="a", is_synced=True),
        LyricsAlternative(lyrics=LYRICSFILE_SAMPLE, format="auto", provider="b", is_synced=True),
        LyricsAlternative(lyrics=TTML_PARAGRAPH_ONLY, format="ttml", provider="c", is_synced=True),
        LyricsAlternative(lyrics=LYRICSFILE_LINES_ONLY, format="lyricsfile", provider="d", is_synced=True),
        LyricsAlternative(lyrics="<x/>", format="srt", provider="e", is_synced=True),
        LyricsAlternative(lyrics="", format="ttml", provider="f", is_synced=True),
    )

    kept = timed_lyrics_formats.validate_alternatives(alternatives)

    assert [(alt.provider, alt.format) for alt in kept] == [("a", "ttml"), ("b", "lyricsfile")]


def test_isrc_ttml_upgrader_applies_only_without_word_synced_alternative(monkeypatch):
    from services.lyrics_upgrades import IsrcTtmlUpgrader

    monkeypatch.setattr(settings, "lyrics_ttml_storage_url", "https://lyrics-storage.test")
    upgrader = IsrcTtmlUpgrader()
    base = LyricsPayload(lyrics="[00:01.00]Hi", is_synced=True, provider="x", inferred_song=_song())

    assert upgrader.applies(base) is False
    with_isrc = LyricsPayload(**{**base.__dict__, "isrc": "USUM72403305"})
    assert upgrader.applies(with_isrc) is True
    plain = LyricsPayload(**{**with_isrc.__dict__, "is_synced": False})
    assert upgrader.applies(plain) is False
    already = LyricsPayload(
        **{
            **with_isrc.__dict__,
            "alternatives": (
                LyricsAlternative(lyrics=LYRICSFILE_SAMPLE, format="lyricsfile", provider="lrclib", is_synced=True),
            ),
        }
    )
    assert upgrader.applies(already) is False
    monkeypatch.setattr(settings, "lyrics_ttml_storage_url", "")
    assert upgrader.applies(with_isrc) is False


def test_isrc_ttml_upgrader_returns_alternative(monkeypatch):
    from services.lyrics_upgrades import isrc_ttml

    async def fake_fetch(isrc):
        assert isrc == "USUM72403305"
        return TTML_SAMPLE.strip()

    monkeypatch.setattr(isrc_ttml, "fetch_ttml_by_isrc", fake_fetch)
    payload = LyricsPayload(
        lyrics="[00:01.00]Hi", is_synced=True, provider="custom", inferred_song=_song(), isrc="USUM72403305"
    )

    alternatives = asyncio.run(isrc_ttml.IsrcTtmlUpgrader().upgrade(payload))

    assert [(alt.format, alt.provider) for alt in alternatives] == [("ttml", "lyrics-storage")]


def _lrclib_row(**overrides):
    row = {
        "id": 7,
        "trackName": "Song",
        "artistName": "Artist",
        "syncedLyrics": "[00:01.20]Hello world",
        "plainLyrics": "Hello world",
        "hasWordSync": True,
        "lyricsfile": LYRICSFILE_SAMPLE,
    }
    row.update(overrides)
    return row


class _FakeLrclibClient:
    def __init__(self, rows):
        self.rows = rows

    async def search(self, query, **_kwargs):
        return self.rows


@pytest.mark.parametrize(
    ("row", "expected_formats"),
    [
        (_lrclib_row(), ["lyricsfile"]),
        (_lrclib_row(hasWordSync=False), []),
        (_lrclib_row(lyricsfile=LYRICSFILE_LINES_ONLY), []),
        (_lrclib_row(lyricsfile=None), []),
    ],
)
def test_lrclib_offers_word_synced_lyricsfile_alternative(row, expected_formats):
    from services.lyrics_providers import LRCLibLyricsProvider

    provider = LRCLibLyricsProvider(base_url="https://lrclib.test", client=_FakeLrclibClient([row]))
    payload = asyncio.run(provider.fetch(_song()))

    assert payload is not None
    assert payload.lyrics == "[00:01.20]Hello world"
    assert [alt.format for alt in payload.alternatives] == expected_formats


def test_queue_sidecar_normalizes_lyricsfile_to_canonical_json():
    from services.queue_service import QueueService

    text, fmt = QueueService._normalize_lyrics_for_storage(LYRICSFILE_SAMPLE, "lyricsfile")

    assert fmt == "json"
    assert json.loads(text)["segments"][0]["words"][0]["word"] == "Hello"
    # Non-timed formats pass through untouched.
    assert QueueService._normalize_lyrics_for_storage("[00:01.00]Hi", "lrc") == ("[00:01.00]Hi", "lrc")


@pytest.mark.parametrize("fmt", ["json", "lrc", "txt"])
def test_declared_lyrics_formats_skip_yaml(monkeypatch, fmt):
    def unexpected_parse(*args, **kwargs):
        pytest.fail("explicit lyrics format reached YAML parser")

    monkeypatch.setattr(lyricsfile_parser.yaml, "load", unexpected_parse)
    assert timed_lyrics_formats.to_canonical_json(LYRICSFILE_SAMPLE, fmt) is None


@pytest.mark.parametrize("extra", [
    "meta_copy: *metadata",
    "extra: {<<: {title: Example}}",
    "extra: " + "[" * 40 + "]" * 40,
    "extra: " + "a" * (256 * 1024),
], ids=["alias", "merge", "depth", "size"])
def test_lyricsfile_rejects_unsupported_yaml(extra):
    source = LYRICSFILE_SAMPLE.replace("metadata:", "metadata: &metadata") + extra
    with pytest.raises(lyricsfile_parser.LyricsfileParseError):
        lyricsfile_parser.load_lyricsfile(source)
    assert timed_lyrics_formats.validate_alternatives((
        LyricsAlternative(lyrics=source, format="lyricsfile", provider="lrclib", is_synced=True),
    )) == ()
