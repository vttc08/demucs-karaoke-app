"""Tests for the online metadata evidence gate."""
from .common import *

from services.metadata_gate import STRONG, WEAK, best_match, clean_candidate_title, evaluate
from services.metadata_providers.base import MetadataCandidate
from services.title_parser import parse_title


def _cand(title, artist, duration=None, rank=0, provider="deezer"):
    return MetadataCandidate(title, artist, duration, rank, provider)


def _eval(raw, candidate, **kwargs):
    context = {key: kwargs.pop(key) for key in ("channel", "known_artists") if key in kwargs}
    parsed = parse_title(raw, **context)
    return evaluate(candidate, raw_title=raw, parsed=parsed, **context, **kwargs)


def test_strong_when_title_and_artist_appear_in_upload():
    result = _eval("Enchanted - Taylor Swift (Karaoke)", _cand("Enchanted", "Taylor Swift"))
    assert result.level == STRONG


def test_strong_uses_channel_as_artist_evidence():
    result = _eval("平凡之路 (歌词版)", _cand("平凡之路", "朴树"), channel="朴树 Pu Shu")
    assert result.level == STRONG


def test_traditional_and_simplified_fold_together():
    result = _eval("周杰倫 Jay Chou【煙花易冷 Fade Away】Official MV", _cand("烟花易冷", "周杰伦"))
    assert result.level == STRONG


def test_rejects_candidate_whose_title_is_not_in_upload():
    assert _eval("Enchanted - Taylor Swift (Karaoke)", _cand("Love Story", "Taylor Swift")) is None


def test_rejects_karaoke_and_cover_candidates():
    raw = "Enchanted - Taylor Swift (Karaoke)"
    assert _eval(raw, _cand("Enchanted (Karaoke Version)", "Taylor Swift")) is None
    assert _eval(raw, _cand("Enchanted", "Karaoke Hits Band")) is None
    assert _eval(raw, _cand("Enchanted (Taylor Swift Cover)", "Taylor Swift")) is None


def test_variant_candidates_need_the_same_variant_upload():
    assert _eval("Sia - Chandelier", _cand("Chandelier (Live)", "Sia")) is None
    assert _eval("Sia - Chandelier (Live)", _cand("Chandelier (Live)", "Sia")).level == STRONG


def test_rejects_artist_title_inside_title_field():
    # LRCLIB user-submitted junk: artist "LatinHype", title "Taylor Swift - Enchanted".
    raw = "Enchanted - Taylor Swift (Karaoke)"
    assert _eval(raw, _cand("Taylor Swift - Enchanted", "LatinHype")) is None


def test_rejects_candidate_crediting_its_own_title_as_artist():
    # YouTube Music result: title "Beautiful Creatures", artists "Beautiful Creatures, Ed Jordan, Alan Glass".
    raw = "Barbatuques - Beautiful Creatures ( LYRIC HD )"
    assert _eval(raw, _cand("Beautiful Creatures", "Beautiful Creatures, Ed Jordan, Alan Glass")) is None
    assert _eval(raw, _cand("Beautiful Creatures", "Barbatuques")).level == STRONG


def test_full_swap_reorients_a_title_first_upload():
    # Parsed artist-first as artist="Enchanted"; the provider's swap is accepted.
    parsed = parse_title("Enchanted - Taylor Swift (Karaoke)")
    assert parsed.artist == "Enchanted"
    result = evaluate(_cand("Enchanted", "Taylor Swift"), raw_title="Enchanted - Taylor Swift (Karaoke)", parsed=parsed)
    assert result.level == STRONG


def test_rejects_swapped_entry_when_title_is_the_channel_artist():
    # LRCLIB entry with artist "In The End" and title "Linkin Park".
    raw = "In The End [Official HD Music Video] - Linkin Park"
    assert _eval(raw, _cand("Linkin Park", "In The End"), channel="Linkin Park") is None


def test_rejects_swapped_entry_when_title_is_a_library_artist():
    raw = "Linkin Park - In The End"
    assert _eval(raw, _cand("Linkin Park", "In The End"), known_artists=["Linkin Park"]) is None


def test_weak_title_only_match_requires_rank_and_duration():
    raw = "Kissing Everywhere"
    assert _eval(raw, _cand("Kissing Everywhere", "Miriam Yeung", 245), duration=250).level == WEAK
    assert _eval(raw, _cand("Kissing Everywhere", "Miriam Yeung", 245), duration=270) is None
    assert _eval(raw, _cand("Kissing Everywhere", "Miriam Yeung", 245)) is None
    assert _eval(raw, _cand("Kissing Everywhere", "Miriam Yeung", 245, rank=3), duration=245) is None


def test_weak_match_rejects_cjk_credit_for_romanised_upload():
    raw = "Da Yue Zai Dong Ji"
    assert _eval(raw, _cand("Da Yue Zai Dong Ji", "陈良泉", 240), duration=240) is None


def test_short_latin_titles_do_not_match_inside_other_words():
    assert _eval("Gotye - Somebody That I Used To Know", _cand("Go", "Gotye")) is None


def test_best_match_prefers_strong_and_duration():
    raw = "Hotel California - Eagles (Karaoke Version)"
    parsed = parse_title(raw)
    result = best_match(
        [
            _cand("Hotel California (Live)", "Eagles", 430, rank=0),
            _cand("Hotel California", "Eagles", 391, rank=1),
            _cand("Hotel California", "Eagles", 300, rank=2),
        ],
        raw_title=raw,
        parsed=parsed,
        duration=392,
    )
    assert (result.candidate.duration, result.level) == (391, STRONG)


def test_clean_candidate_title_drops_version_suffixes():
    assert clean_candidate_title("Hotel California (2013 Remaster)") == "Hotel California"
    assert clean_candidate_title("In the End - Live at Milton Keynes") == "In the End"
    assert clean_candidate_title("Yesterday - Remastered 2009") == "Yesterday"
    assert clean_candidate_title("(I Can't Get No) Satisfaction") == "(I Can't Get No) Satisfaction"


def test_two_letter_artist_names_are_evidence():
    assert _eval("U2 - With Or Without You (Karaoke)", _cand("With Or Without You", "U2")).level == STRONG


def test_rejects_hyphenated_name_split_into_artist_and_title():
    # LRCLIB junk entry: artist "Marshmello & Anne", title "Marie".
    raw = "Marshmello & Anne-Marie - FRIENDS (Lyric Video) *OFFICIAL FRIENDZONE ANTHEM*"
    assert _eval(raw, _cand("Marie", "Marshmello & Anne")) is None
    assert _eval(raw, _cand("FRIENDS", "Marshmello & Anne-Marie")).level == STRONG


def test_latin_titles_match_on_word_boundaries():
    # Codex review: "Wonder" by Oasis must not pass for "Wonderwall".
    raw = "Oasis - Wonderwall (Official Video)"
    assert _eval(raw, _cand("Wonder", "Oasis")) is None
    assert _eval(raw, _cand("Wonderwall", "Oasis")).level == STRONG


def test_version_suffix_with_dash_is_cleaned_before_mistag_check():
    raw = "Hotel California - Eagles (Karaoke Version)"
    assert _eval(raw, _cand("Hotel California - 2013 Remaster", "Eagles")).level == STRONG


def test_latin_name_next_to_cjk_still_matches():
    result = _eval("周杰倫Jay Chou【煙花易冷 Fade Away】", _cand("Fade Away", "Jay Chou"))
    assert result.level == STRONG
