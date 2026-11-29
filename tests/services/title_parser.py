"""Tests for the local YouTube-title parser (services/title_parser.py)."""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

import pytest

from services.chinese_lyrics_service import ChineseLyricsService
from services.title_parser import parse_title

CORPUS_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "metadata_title_corpus.json"


# --------------------------------------------------------------------------- separators


def test_hyphenated_artist_name_is_not_split():
    parsed = parse_title("Marshmello & Anne-Marie - FRIENDS (Lyrics)")
    assert parsed.artist == "Marshmello & Anne-Marie"
    assert parsed.title == "FRIENDS"


@pytest.mark.parametrize("artist", ["a-ha", "Jay-Z", "Eazy-E"])
def test_unspaced_hyphen_is_kept_inside_names(artist):
    parsed = parse_title(f"{artist} - Some Song")
    assert parsed.artist == artist
    assert parsed.title == "Some Song"


def test_unspaced_hyphen_alone_is_title_only():
    parsed = parse_title("Jay-Z")
    assert parsed.title == "Jay-Z"
    assert parsed.artist is None


def test_dash_next_to_cjk_is_a_separator():
    parsed = parse_title("鳳凰傳奇-荷塘月色(KTV)")
    assert parsed.artist == "鳳凰傳奇"
    assert parsed.title == "荷塘月色"


def test_pipe_separated_vendor_segments_are_dropped():
    parsed = parse_title("Chandelier - Sia | Karaoke Version | KaraFun")
    assert {parsed.title, parsed.artist} == {"Chandelier", "Sia"}


def test_leading_label_with_fullwidth_colon_is_dropped():
    parsed = parse_title("伴唱：大約在冬季(齊秦)")
    assert parsed.title == "大約在冬季"
    assert parsed.artist == "齊秦"


# --------------------------------------------------------------------------- noise


@pytest.mark.parametrize(
    "raw",
    [
        "Sia - Chandelier (Official Video)",
        "Sia - Chandelier [Official Lyric Video]",
        "Sia - Chandelier (Karaoke Version)",
        "Sia - Chandelier Karaoke 【With Guide Melody】 Instrumental",
        "Sia - Chandelier (Lyrics) \"I'm gonna swing from the chandelier From the chandelier\"",
        "Sia - Chandelier 🎤 Karaoke ⚡",
    ],
)
def test_noise_is_removed_without_losing_artist(raw):
    parsed = parse_title(raw)
    assert parsed.artist == "Sia"
    assert parsed.title == "Chandelier"


def test_karaoke_flag_is_reported():
    assert parse_title("Sia - Chandelier (Karaoke Version)").is_karaoke is True
    assert parse_title("Sia - Chandelier (Official Video)").is_karaoke is False


def test_cjk_noise_keywords_match_without_word_boundaries():
    parsed = parse_title("朴樹 - 平凡之路 KTV  (伴奏)")
    assert parsed.artist == "朴樹"
    assert parsed.title == "平凡之路"


def test_noise_segment_does_not_swallow_following_artist():
    parsed = parse_title("Kenny Loggins - Danger Zone - Karaoke Version from Zoom Karaoke")
    assert parsed.artist == "Kenny Loggins"
    assert parsed.title == "Danger Zone"


def test_removed_interior_bracket_acts_as_boundary():
    parsed = parse_title("月亮惹的禍〈華語〉張宇〈卡拉伴奏版〉")
    assert parsed.title == "月亮惹的禍"
    assert parsed.artist == "張宇"


# --------------------------------------------------------------------------- brackets and credits


def test_featuring_credit_moves_to_featured():
    parsed = parse_title("Illenium - Beautiful Creatures (feat. MAX)")
    assert parsed.artist == "Illenium"
    assert parsed.title == "Beautiful Creatures"
    assert parsed.featured == "MAX"


def test_inline_featuring_credit_moves_to_featured():
    parsed = parse_title("Katy Perry - Dark Horse ft. Juicy J")
    assert parsed.artist == "Katy Perry"
    assert parsed.title == "Dark Horse"
    assert parsed.featured == "Juicy J"


def test_variant_qualifier_is_kept_separately():
    parsed = parse_title("Eagles - Hotel California (Live 1977) (Official Video) [HD]")
    assert parsed.title == "Hotel California"
    assert parsed.artist == "Eagles"
    assert any("Live" in q for q in parsed.qualifiers)


def test_attribution_phrase_names_the_artist():
    parsed = parse_title("Stand by Me (Made Famous by Ben E. King) [Karaoke Version]")
    assert parsed.title == "Stand by Me"
    assert parsed.artist == "Ben E. King"
    assert parsed.confidence == "high"


def test_bare_by_inside_a_title_is_not_attribution():
    parsed = parse_title("Stand by Me")
    assert parsed.title == "Stand by Me"
    assert parsed.artist is None


def test_interior_noise_bracket_marks_its_segment_as_title():
    parsed = parse_title("Black Valentine (Karaoke) - Caro Emerald")
    assert parsed.title == "Black Valentine"
    assert parsed.artist == "Caro Emerald"


def test_double_angle_brackets_mark_the_title():
    parsed = parse_title("朴树《平凡之路》Official MV")
    assert parsed.artist == "朴树"
    assert parsed.title == "平凡之路"
    assert parsed.confidence == "high"


def test_lenticular_bracket_title_is_kept_when_it_is_not_a_label():
    parsed = parse_title("周杰倫 Jay Chou【煙花易冷 Fade Away】Official MV")
    assert parsed.artist == "周杰倫"
    assert parsed.title == "煙花易冷"
    assert "Fade Away" in parsed.title_aliases


def test_lenticular_bracket_label_is_dropped():
    parsed = parse_title("【纯享】#张宇 演绎《月亮惹的祸》")
    assert parsed.title == "月亮惹的祸"


def test_pinyin_title_uses_cjk_alias_in_brackets():
    parsed = parse_title("Wo De Ge Sheng Li ( 我的歌声里 ) Female Karaoke Mandarin - No Vocal")
    assert parsed.title == "我的歌声里"
    assert "Wo De Ge Sheng Li" in parsed.title_aliases
    assert parsed.artist is None


def test_romanised_duplicate_of_cjk_artist_is_collapsed():
    parsed = parse_title("張宇 Phil Chang -  月亮惹的禍 Troubled By The Moon (官方完整版MV)")
    assert parsed.artist == "張宇"
    assert parsed.title == "月亮惹的禍"


# --------------------------------------------------------------------------- unicode preservation


def test_accents_and_non_latin_text_are_preserved():
    parsed = parse_title("Beyoncé - Déjà Vu (Official Video)")
    assert parsed.artist == "Beyoncé"
    assert parsed.title == "Déjà Vu"
    parsed = parse_title("[Karaoke] Hôn Mọi Nơi - Dương Thiên Hoa (Tiếng Quảng Đông)")
    assert "Hôn Mọi Nơi" in (parsed.title, parsed.artist)


# --------------------------------------------------------------------------- evidence and orientation


def test_topic_channel_supplies_the_artist():
    parsed = parse_title("荷塘月色", channel="凤凰传奇 - Topic")
    assert parsed.title == "荷塘月色"
    assert parsed.artist == "凤凰传奇"
    assert parsed.confidence == "high"


def test_release_topic_channel_is_not_an_artist():
    parsed = parse_title("東方之珠", channel="Release - Topic")
    assert parsed.artist is None


def test_matching_channel_orients_title_first_upload():
    parsed = parse_title("In The End [Official HD Music Video] - Linkin Park", channel="Linkin Park")
    assert parsed.artist == "Linkin Park"
    assert parsed.title == "In The End"
    assert "channel" in parsed.reasons


def test_non_matching_channel_is_never_the_artist():
    parsed = parse_title("我的歌声里 曲婉婷 (歌词版)", channel="GM Lyric")
    assert parsed.artist != "GM Lyric"
    parsed = parse_title("In the End", channel="Linkin Park")
    assert parsed.artist is None


def test_known_artist_orients_title_first_upload():
    parsed = parse_title("Hotel California - Eagles (Karaoke Version)", known_artists={"Eagles"})
    assert parsed.artist == "Eagles"
    assert parsed.title == "Hotel California"
    assert parsed.confidence == "high"


def test_known_artist_matches_across_scripts():
    parsed = parse_title("烟花易冷 周杰伦", known_artists={"周杰倫"})
    assert parsed.artist == "周杰伦"
    assert parsed.title == "烟花易冷"


def test_apostrophe_suffix_is_not_a_lowercase_title_word():
    parsed = parse_title("Eagles – Hotel California 🎤 Karaoke ⚡Rock 70's", known_artists={"Eagles"})
    assert parsed.artist == "Eagles"
    assert parsed.title == "Hotel California"


def test_channel_that_is_a_library_artist_names_title_only_upload():
    parsed = parse_title(
        "Kissing Everywhere",
        channel="Miriam Yeung 楊千嬅 : MY LIVE TV",
        known_artists={"杨千嬅"},
    )
    assert parsed.artist == "杨千嬅"
    assert parsed.title == "Kissing Everywhere"
    assert "channel-library-artist" in parsed.reasons


def test_library_artist_must_match_whole_channel_words():
    parsed = parse_title("Chandelier", channel="Asian Karaoke Hits", known_artists={"Sia"})
    assert parsed.artist is None


def test_space_separated_cjk_without_evidence_is_low_confidence():
    parsed = parse_title("朴树 平凡之路")
    assert parsed.confidence == "low"
    assert parsed.artist is None


def test_space_separated_cjk_is_split_by_known_artist():
    parsed = parse_title("朴树 平凡之路", known_artists={"朴树"})
    assert parsed.artist == "朴树"
    assert parsed.title == "平凡之路"


def test_explicit_artist_hint_is_trusted():
    parsed = parse_title("Heat Waves (Official Video)", artist_hint="Glass Animals")
    assert parsed.artist == "Glass Animals"
    assert parsed.title == "Heat Waves"


def test_multi_artist_segment_is_treated_as_artist():
    parsed = parse_title("FRIENDS - Anne Marie, Marshmello (Karaoke Songs With Lyrics - Original Key)")
    assert parsed.title == "FRIENDS"
    assert parsed.artist == "Anne Marie, Marshmello"


def test_title_only_input_is_low_confidence():
    parsed = parse_title("Kissing Everywhere")
    assert parsed.title == "Kissing Everywhere"
    assert parsed.artist is None
    assert parsed.confidence == "low"


def test_artist_first_without_evidence_is_medium_confidence():
    parsed = parse_title("Carys - No More (Official Music Video)")
    assert parsed.artist == "Carys"
    assert parsed.confidence == "medium"


def test_empty_input():
    parsed = parse_title("   ")
    assert parsed.title == ""
    assert parsed.artist is None
    assert parsed.confidence == "low"


# --------------------------------------------------------------------------- corpus benchmark

_CHINESE = ChineseLyricsService()


def _fold(text: str | None) -> str:
    if not text:
        return ""
    text = _CHINESE.simplify_text(unicodedata.normalize("NFKC", text)).casefold()
    text = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
    text = text.replace("&", " and ").replace("'", "").replace("’", "")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


def _matches(value: str | None, aliases: list[str]) -> bool:
    folded = _fold(value)
    if not folded:
        return False
    return any(_fold(alias) and (_fold(alias) in folded or folded in _fold(alias)) for alias in aliases)


def _artist_matches(value: str | None, aliases: list[str]) -> bool:
    if not value:
        return False
    parts = [value, *re.split(r"\s*(?:,|&|/|、| and | x )\s*", value)]
    return any(len(_fold(part)) > 1 and _matches(part, aliases) for part in parts)


def _judge(item: dict, parsed) -> str:
    title_ok = _matches(parsed.title, item["titles"])
    if title_ok and _artist_matches(parsed.artist, item["artists"]):
        return "correct"
    if title_ok and not parsed.artist:
        return "title_only"
    return "wrong"


def _corpus() -> list[dict]:
    return json.loads(CORPUS_PATH.read_text(encoding="utf-8"))["items"]


def _score(**context_for) -> dict[str, list[str]]:
    buckets: dict[str, list[str]] = {"correct": [], "title_only": [], "wrong": []}
    for item in _corpus():
        kwargs = context_for["context"](item)
        parsed = parse_title(item["title"], **kwargs)
        buckets[_judge(item, parsed)].append(f"{item['title']!r} -> {parsed.artist!r} / {parsed.title!r}")
    return buckets


def _library_artists() -> set[str]:
    return set(json.loads(CORPUS_PATH.read_text(encoding="utf-8"))["library_artists"])


# Guards measured on the corpus (see docs/metadata-inference-provider-research.md).
# Without any context, "Title - Artist" karaoke uploads are genuinely ambiguous;
# channel and library evidence resolve most of them.
def test_corpus_title_only_context():
    buckets = _score(context=lambda item: {})
    assert len(buckets["correct"]) >= 95, buckets["wrong"]
    assert len(buckets["wrong"]) <= 12, buckets["wrong"]


def test_corpus_with_channel_context():
    buckets = _score(context=lambda item: {"channel": item["channel"]})
    assert len(buckets["correct"]) >= 101, buckets["wrong"]
    assert len(buckets["wrong"]) <= 8, buckets["wrong"]


def test_corpus_with_channel_and_library_context():
    library = _library_artists()
    buckets = _score(context=lambda item: {"channel": item["channel"], "known_artists": library})
    assert len(buckets["correct"]) >= 112, buckets["wrong"]
    assert len(buckets["wrong"]) <= 4, buckets["wrong"]


def test_corpus_channel_never_becomes_unmatched_artist():
    offenders = []
    for item in _corpus():
        channel = item["channel"]
        if not channel:
            continue
        parsed = parse_title(item["title"], channel=channel)
        topic = channel.endswith(" - Topic") and not channel.startswith("Release")
        if parsed.artist == channel and not topic and _fold(channel) not in _fold(item["title"]):
            offenders.append((item["title"], channel))
    assert offenders == []
