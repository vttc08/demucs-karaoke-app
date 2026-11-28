"""Evidence gate for online metadata candidates.

A provider result is only accepted when the YouTube upload itself supports it:

* **strong** - the candidate title appears in the YouTube title and the
  candidate artist appears in the title or channel (or equals the parsed artist);
* **weak** - title-only uploads: exact parsed title, top-3 rank, and a duration
  within ``WEAK_DURATION_TOLERANCE_SECONDS`` of the video.

Everything else is rejected, so a provider can only confirm or reorient what
the upload already says, never invent an unrelated artist.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

from services.metadata_providers.base import MetadataCandidate
from services.title_parser import ParsedTitle, fold_key

STRONG = "strong"
WEAK = "weak"
WEAK_DURATION_TOLERANCE_SECONDS = 10
WEAK_MAX_RANK = 2

# Versions that are never the song's own lyrics source.
_ALWAYS_REJECT_RE = re.compile(
    r"(?i)karaoke|originally performed|made famous|in the style of|tribute|instrumental|"
    r"伴奏|卡拉\s*ok|[(\[（][^)\]）]*\bcover\b|\bcover(?:ed)? by\b|翻唱|\bktv\b"
)
# Variants accepted only when the upload is the same variant.
_VARIANT_RE = re.compile(r"(?i)\b(remix|slowed|sped up|8d|nightcore|lofi|lo-fi|piano version|live)\b")
_CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿぀-ヿ가-힯]")
_TRAILING_BRACKET_RE = re.compile(r"\s*[(\[（【][^()\[\]（）【】]*[)\]）】]\s*$")
_TRAILING_VERSION_RE = re.compile(
    r"\s+[-–—]\s+[^-–—]*\b(?:remaster(?:ed)?|version|mix|edit|mono|stereo|live)\b[^-–—]*$", re.IGNORECASE
)
_ARTIST_SPLIT_RE = re.compile(r"\s*(?:,|&|/|、|\band\b|\bx\b|\bfeat\.?|\bft\.?|\bwith\b)\s*", re.IGNORECASE)
_TOPIC_SUFFIX_RE = re.compile(r"\s*-\s*Topic$", re.IGNORECASE)
_CHANNEL_NOISE_RE = re.compile(r"(?i)vevo$|\bofficial\b|\bmusic\b|\bchannel\b|官方|频道|頻道")


@dataclass(frozen=True)
class GateResult:
    candidate: MetadataCandidate
    level: str
    score: float


def clean_candidate_title(title: str) -> str:
    """Drop trailing version qualifiers such as ``(2013 Remaster)`` or ``- Live``."""
    value = title.strip()
    while True:
        stripped = _TRAILING_VERSION_RE.sub("", _TRAILING_BRACKET_RE.sub("", value)).strip()
        if not stripped or stripped == value:
            return value
        value = stripped


def _min_key_length(key: str) -> int:
    return 1 if _CJK_RE.search(key) else 3


_CJK_RUN_RE = re.compile(r"([㐀-䶿一-鿿豈-﫿぀-ヿ가-힯]+)")


def _spaced_key(text: str) -> str:
    """Folded words separated by single spaces; CJK runs become their own words."""
    value = _CJK_RUN_RE.sub(r" \1 ", text or "")
    words = [fold_key(word) for word in re.split(r"[\s\W_]+", value)]
    return " ".join(word for word in words if word)


def _contains(evidence: str, text: str) -> bool:
    """Whether ``text`` occurs in ``evidence``: on word boundaries for Latin text
    ("Wonder" is not in "Wonderwall"), as a folded substring for CJK text."""
    key = fold_key(text)
    if not key:
        return False
    if _CJK_RE.search(key):
        return key in fold_key(evidence)
    return f" {_spaced_key(text)} " in f" {_spaced_key(evidence)} "


def _title_variants(title: str) -> list[str]:
    base = re.sub(r"\([^)]*\)|\[[^\]]*\]|（[^）]*）", " ", title).strip()
    variants: list[str] = []
    for value in (base, clean_candidate_title(title)):
        key = fold_key(value)
        if key and len(key) >= _min_key_length(key) and value not in variants:
            variants.append(value)
    return variants


def _artist_parts(artist: str) -> list[str]:
    # Two characters is enough for names such as "U2" or "MØ".
    parts = [part.strip() for part in _ARTIST_SPLIT_RE.split(artist or "")]
    return [part for part in parts if len(fold_key(part)) >= min(2, _min_key_length(fold_key(part)))]


def _channel_key(channel: Optional[str]) -> str:
    name = _TOPIC_SUFFIX_RE.sub("", channel or "")
    return fold_key(_CHANNEL_NOISE_RE.sub(" ", name))


def evaluate(
    candidate: MetadataCandidate,
    *,
    raw_title: str,
    parsed: ParsedTitle,
    channel: Optional[str] = None,
    duration: Optional[int] = None,
    known_artists: Iterable[str] = (),
) -> Optional[GateResult]:
    """Return the acceptance level and score for one candidate, or ``None``."""
    title, artist = candidate.title or "", candidate.artist or ""
    if not title.strip() or not artist.strip():
        return None
    combined = f"{title} {artist}"
    if _ALWAYS_REJECT_RE.search(combined):
        return None
    for match in _VARIANT_RE.finditer(combined):
        if not re.search(rf"(?i)\b{re.escape(match.group(1))}\b", raw_title):
            return None
    clean_title = clean_candidate_title(title)
    if re.search(r"\s[-–—]\s", clean_title):
        # "Artist - Title" inside a title field is a mis-tagged (user-submitted) entry.
        return None
    for part in _ARTIST_SPLIT_RE.split(artist):
        part = part.strip()
        if part and re.search(rf"(?i){re.escape(part)}-{re.escape(clean_title)}\b", raw_title):
            # A hyphenated name split into artist and title ("Anne-Marie" -> "Anne" / "Marie").
            return None

    channel_name = _TOPIC_SUFFIX_RE.sub("", channel or "")
    evidence = f"{raw_title} {channel_name}"
    variants = _title_variants(title)
    if not variants or not any(_contains(evidence, variant) for variant in variants):
        return None
    variant_keys = {fold_key(variant) for variant in variants}

    artist_parts = _artist_parts(artist)
    if not artist_parts:
        return None
    artists = [fold_key(part) for part in artist_parts]
    parsed_title_key = fold_key(parsed.title or "")
    parsed_artist_key = fold_key(parsed.artist or "")
    if any(key in variant_keys for key in artists):
        # The candidate's own title credited as its artist.
        return None
    is_full_swap = bool(parsed_artist_key) and parsed_artist_key in variant_keys
    if not is_full_swap and any(key == parsed_title_key for key in artists):
        # The upload's song title credited as an artist of some other track
        # (e.g. "Beautiful Creatures"); a full artist/title swap is a reorientation.
        return None
    channel_key = _channel_key(channel)
    known_keys = {fold_key(name) for name in known_artists}
    known_keys.discard("")
    if any((channel_key and key == channel_key) or key in known_keys for key in variant_keys):
        # Title equals the uploader or a library artist: a swapped (mis-tagged) entry.
        return None

    artist_ok = any(_contains(evidence, part) for part in artist_parts) or (
        bool(parsed_artist_key) and parsed_artist_key in artists
    )
    duration_ok = bool(candidate.duration and duration) and abs(candidate.duration - duration) <= WEAK_DURATION_TOLERANCE_SECONDS
    score = 100.0 - 3.0 * candidate.rank
    if duration_ok:
        # Closer durations are better evidence of the same recording.
        score += 20.0 - abs(candidate.duration - duration)
    if artist_ok:
        return GateResult(candidate, STRONG, score + 60.0)

    candidate_has_cjk = bool(_CJK_RE.search(combined))
    if (
        not parsed.artist
        and candidate.rank <= WEAK_MAX_RANK
        and parsed_title_key in variant_keys
        and duration_ok
        # A romanised (pinyin) upload cannot vouch for a CJK-credited cover.
        and (not candidate_has_cjk or bool(_CJK_RE.search(raw_title)))
    ):
        return GateResult(candidate, WEAK, score)
    return None


def best_match(
    candidates: Sequence[MetadataCandidate],
    *,
    raw_title: str,
    parsed: ParsedTitle,
    channel: Optional[str] = None,
    duration: Optional[int] = None,
    known_artists: Iterable[str] = (),
) -> Optional[GateResult]:
    known = tuple(known_artists)
    best: Optional[GateResult] = None
    for candidate in candidates:
        result = evaluate(
            candidate,
            raw_title=raw_title,
            parsed=parsed,
            channel=channel,
            duration=duration,
            known_artists=known,
        )
        if result and (best is None or result.score > best.score):
            best = result
    return best
