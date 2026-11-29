"""Keyless parsing of noisy YouTube/filename titles into artist and title.

The pipeline splits a title into segments, classifies each segment, and then
orients artist/title using explicit evidence (channel, library artists, title
markers, attribution phrases) instead of guessing from capitalisation. The
result carries a confidence level so callers can decide whether an online
catalog lookup is worth making.

Several techniques (multilingual karaoke keyword lists, attribution phrases,
CJK bracket conventions) follow ideas from PiKaraoke's metadata parser
(https://github.com/vicwomg/pikaraoke); the code here is an independent
implementation.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Iterable, Optional

from services.chinese_lyrics_service import ChineseLyricsService

try:
    from pypinyin import lazy_pinyin
except ImportError:  # pragma: no cover - dependency is installed in normal runs
    lazy_pinyin = None

HIGH = "high"
MEDIUM = "medium"
LOW = "low"

# Internal markers (Private Use Area code points, which ``\\s`` does
# not match). BOUNDARY splits segments; NOISE_MARK records that a noise
# bracket was removed from a segment; PERFORMER_MARK follows a segment that a
# "X 演唱 Y" style phrase names as the performer.
BOUNDARY = "\ue000"
NOISE_MARK = "\ue001"
PERFORMER_MARK = "\ue002"
# TITLE_OPEN/TITLE_CLOSE wrap text known to be the song title; TITLE_FLAG marks
# the segment it appears in as the title.
TITLE_OPEN = "\ue003"
TITLE_CLOSE = "\ue004"
TITLE_FLAG = "\ue005"

_CJK = r"㐀-䶿一-鿿豈-﫿぀-ゟ゠-ヿ가-힯"
_CJK_RE = re.compile(f"[{_CJK}]")
_CJK_RUN_RE = re.compile(f"[{_CJK}]+")
_HAN_ONLY_RE = re.compile(r"^[㐀-䶿一-鿿豈-﫿]+$")

# --------------------------------------------------------------------------- vocabularies

# Tokens that mean "this upload is a karaoke/instrumental track".
_KARAOKE_TOKENS = {
    "karaoke", "karaokê", "kareoke", "karafun", "instrumental", "instrumentals", "ktv",
    "minusone", "noraebang", "singalong",
}
# Production and presentation labels; noise anywhere in a segment.
_STRONG_NOISE_TOKENS = _KARAOKE_TOKENS | {
    "official", "lyric", "lyrics", "mv", "hd", "hq", "4k", "8k", "1080p", "720p", "pinyin",
    "hdtv", "flac", "cc", "songjam", "singkaraoke", "coversph", "romanized",
}
# Labels that are only noise at the edges of a segment or in a noise-only segment.
_WEAK_NOISE_TOKENS = {
    "music", "video", "audio", "version", "ver", "full", "song", "songs", "male", "female",
    "vocal", "vocals", "bv", "guide", "melody", "original", "key", "scrolling", "complete",
    "completo", "new", "visualizer", "zoom", "sing", "king", "piano", "eng", "english",
    "mandarin", "cantonese", "chinese", "trad", "traditional", "simplified", "hindi", "हिंदी",
    "subtitles", "sub", "subs", "lead", "backing", "track", "lyricvideo", "musicvideo",
}
# Glue words allowed inside a noise-only segment ("Karaoke Version from Zoom Karaoke").
_FILLER_TOKENS = {
    "with", "without", "no", "from", "by", "the", "and", "on", "screen", "of", "in", "&",
    "+", "for",
}
_VARIANT_RE = re.compile(
    r"(?i)\b(?:live|acoustic|remaster(?:ed)?|demo|unplugged|remix|mix|edit|session|"
    r"cover|extended|version|tour|taylor'?s|re-?recorded|deluxe|encore|reprise|stripped)\b"
)
# CJK labels; matched as substrings because CJK has no word boundaries.
_CJK_NOISE_RE = re.compile(
    r"卡拉\s*ok(?:araoke)?|ktv版?|伴奏版?|伴唱|纯伴奏|純伴奏|纯音乐|純音樂|无人声|無人聲|导唱|導唱|消音|"
    r"歌词版|歌詞版|动态歌词|動態歌詞|歌词字幕|歌詞字幕|歌词|歌詞|字幕|高清版?|高音质|高音質|"
    r"无损音乐|無損音樂|无损|無損|纯享|純享|官方完整版|官方|完整版|拼音|原版|清晰|"
    r"国语|國語|粤语|粵語|华语|華語|无杂音版|無雜音版|现场|現場|翻唱|"
    r"カラオケ|オフボーカル|노래방|가사|해석|번역|자막|diy|mv",
    re.IGNORECASE,
)
# Generic words that are labels only when they make up a whole segment ("音乐").
_CJK_LOOSE_NOISE_RE = re.compile(r"音乐|音樂|版本|版")
# "X 演唱 Y": X performs Y.
_PERFORMER_RE = re.compile(r"(?:演唱|献唱|獻唱|演绎|演繹)(?:歌曲)?")
_ATTRIBUTION_PHRASES = (
    "originally performed by", "as popularized by", "popularized by", "made famous by",
    "in the style of", "as made famous by",
)
_ATTRIBUTION_ALT = "|".join(p.replace(" ", r"\s+") for p in _ATTRIBUTION_PHRASES)
_BRACKET_ATTRIBUTION_RE = re.compile(rf"(?i)^(?:{_ATTRIBUTION_ALT}|by)[:\s]+(.+)$")
_INLINE_ATTRIBUTION_RE = re.compile(rf"(?i)\s+(?:{_ATTRIBUTION_ALT})[:\s]+(.+)$")
_FEAT_RE = re.compile(r"(?i)(?:^|\s)(?:feat\.?|ft\.?|featuring)\s+(.+)$")
_MULTI_ARTIST_RE = re.compile(r"\s(?:&|x|×|and)\s|,\s|、|/", re.IGNORECASE)
_PRONOUN_RE = re.compile(
    r"(?i)\b(?:i|i'm|i'll|i've|me|my|you|you're|your|we|she|he|it's|who's|don't|can't|won't)\b"
)
_LOWER_STOPWORDS = {
    "a", "an", "the", "of", "and", "or", "in", "on", "at", "to", "by", "for", "de", "la", "le",
    "el", "da", "di", "y", "vs", "x", "with",
}
# Common Chinese surnames (simplified and traditional). Used only as weak evidence.
_CJK_SURNAMES = set(
    "王李张張刘劉陈陳杨楊黄黃赵趙吴吳周徐孙孫马馬朱胡郭何高林罗羅郑鄭梁谢謝宋唐许許韩韓冯馮邓鄧曹彭曾肖"
    "萧蕭田董袁潘于蒋蔣蔡余杜叶葉程苏蘇魏吕呂丁任沈姚卢盧姜崔钟鍾谭譚陆陸汪范金石廖贾賈夏韦韋付方白"
    "邹鄒孟熊秦邱江尹薛闫閻段雷侯龙龍史陶黎贺賀顾顧毛郝龚龔邵万萬钱錢严嚴覃武戴莫孔向汤湯常温溫康施"
    "文牛樊葛邢安齐齊易乔喬伍庞龐颜顏倪庄莊聂聶章鲁魯岳翟殷詹申欧歐耿关關兰蘭焦俞左柳甘祝包宁寧尚符舒"
    "阮柯纪紀梅童凌毕畢单單季裴霍涂成苗谷盛曲翁冉骆駱蓝藍路游辛靳管柴蒙鲍鮑华華喻祁蒲房滕屈饶饒解牟"
    "艾尤阳陽穆司卓古吉缪繆简簡车車项項连連麦麥褚娄婁窦竇戚岑景党宫宮费費卜冷晏席卫衛米柏宗瞿桂全佟"
    "应應臧闵閔苟邬鄔边邊卞姬师師仇栾欒隋商刁沙荣榮巫寇桑郎甄丛叢仲虞敖巩鞏佘池查麻苑迟遲邝鄺封谈談"
    "匡鞠惠荆荊冀郁胥班储儲栗燕楚鄢劳勞谌諶奚皮粟冼朴"
)
_CJK_COMPOUND_SURNAMES = {"欧阳", "歐陽", "司马", "司馬", "上官", "诸葛", "諸葛", "东方", "東方", "司徒", "慕容"}
# Karaoke vendors whose uploads are consistently "Title - Artist".
_TITLE_FIRST_CHANNELS = ("karafun", "musisikaraoke", "edkara")
_CHANNEL_SUFFIX_RE = re.compile(
    r"(?i)\s*(?:-\s*topic|vevo|official(?:\s+(?:channel|music|youtube))?|官方(?:頻道|频道)?|"
    r"music|tv|channel)\s*$"
)

_BRACKET_RE = re.compile(
    r"\(([^()\[\]]*)\)|\[([^()\[\]]*)\]|〈([^〈〉]*)〉|【([^【】]*)】|《([^《》]*)》|『([^『』]*)』|"
    r"「([^「」]*)」|“([^“”]*)”|\"([^\"]*)\"|\*([^*]+)\*"
)
_BRACKET_KINDS = ("(", "[", "〈", "【", "《", "『", "「", "“", "\"", "*")
_STRAY_BRACKETS_RE = re.compile(r"[()\[\]〈〉【】《》『』「」“”*]")
_SEPARATOR_RE = re.compile(
    rf"\s+[-–—]+\s+|\s*[–—]\s*|\s*[|｜]\s*|\s+/\s+|(?<=[{_CJK}])\s*-+\s*|\s*-+\s*(?=[{_CJK}])|"
    rf"^\s*-+\s*|\s*-+\s*$|[{BOUNDARY}]"
)
_LEADING_LABEL_RE = re.compile(r"^\s*([^\s:]{1,12})\s*:\s*")

_chinese = ChineseLyricsService()


@dataclass(frozen=True)
class ParsedTitle:
    """Structured result of parsing one title."""

    title: str
    artist: Optional[str]
    featured: Optional[str] = None
    qualifiers: tuple[str, ...] = ()
    title_aliases: tuple[str, ...] = ()
    is_karaoke: bool = False
    confidence: str = LOW
    reasons: tuple[str, ...] = ()


@dataclass
class _Segment:
    text: str
    aliases: list[str] = field(default_factory=list)
    title_marker: bool = False
    performer: bool = False
    noise_bracket: bool = False
    artist_score: int = 0
    title_score: int = 0
    reasons: list[str] = field(default_factory=list)


@dataclass
class _Context:
    featured: Optional[str] = None
    qualifiers: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    attribution_artist: Optional[str] = None
    name_candidates: list[str] = field(default_factory=list)
    is_karaoke: bool = False


# --------------------------------------------------------------------------- folding helpers


@lru_cache(maxsize=8192)
def fold_key(text: str) -> str:
    """Comparison key: simplified Chinese, case/accent folded, punctuation removed."""
    if not text:
        return ""
    value = _chinese.simplify_text(unicodedata.normalize("NFKC", text)).casefold()
    value = "".join(ch for ch in unicodedata.normalize("NFKD", value) if not unicodedata.combining(ch))
    value = value.replace("&", "and")
    return re.sub(r"[\W_]+", "", value)


_TOKEN_EDGE_PUNCTUATION = "\"'“”‘’.,:;!?()[]{}<>《》「」『』【】…*~-_/\\|"


def _tokens(text: str) -> list[str]:
    """Lower-cased words with edge punctuation removed (keeps marks such as हिंदी intact)."""
    tokens = []
    for raw in text.split():
        token = raw.strip(_TOKEN_EDGE_PUNCTUATION).casefold()
        if token or raw in {"&", "+"}:
            tokens.append(token or raw)
    return tokens


def _is_noise_token(token: str) -> bool:
    token = token.strip(".").replace("’", "'")
    return token in _STRONG_NOISE_TOKENS or token in _WEAK_NOISE_TOKENS or bool(_CJK_NOISE_RE.fullmatch(token))


def _is_noise_text(text: str) -> bool:
    """True when every token is a label/filler and at least one is a label."""
    stripped = _CJK_LOOSE_NOISE_RE.sub(" ", _CJK_NOISE_RE.sub(" ", text))
    tokens = _tokens(stripped)
    had_cjk_noise = stripped != text
    if not tokens:
        return had_cjk_noise or not re.search(r"\w", text)
    meaningful = [t for t in tokens if t not in _FILLER_TOKENS and not t.isdigit()]
    if not meaningful:
        return had_cjk_noise or any(_is_noise_token(t) for t in tokens)
    return all(_is_noise_token(t) for t in meaningful)


def _has_karaoke_word(text: str) -> bool:
    if re.search(r"卡拉\s*ok|ktv|伴奏|伴唱|纯音乐|純音樂|导唱|導唱|カラオケ|노래방", text, re.IGNORECASE):
        return True
    return any(t.strip(".") in _KARAOKE_TOKENS for t in _tokens(text))


def _pinyin_key(text: str) -> str:
    if lazy_pinyin is None:
        return ""
    return "".join(lazy_pinyin(_chinese.simplify_text(text))).casefold()


def _is_pinyin_of(latin: str, han: str) -> bool:
    key = fold_key(latin)
    return bool(key) and key == _pinyin_key(han)


# --------------------------------------------------------------------------- stage 1: normalise


def _normalise(raw: str) -> str:
    text = unicodedata.normalize("NFKC", raw).replace("_", " ")
    chars = []
    for ch in text:
        category = unicodedata.category(ch)
        if category == "So" or category == "Cs":
            chars.append(f" {BOUNDARY} ")
        elif ch in "#＃":
            chars.append(" ")
        elif ch == "　":
            chars.append(" ")
        else:
            chars.append(ch)
    return re.sub(r"[ \t]+", " ", "".join(chars)).strip()


# --------------------------------------------------------------------------- stage 2: brackets


def _replace_pinyin_aliases(text: str, ctx: _Context) -> str:
    """'Wo De Ge Sheng Li ( 我的歌声里 )' and '荷塘月色 (Hétáng Yuèsè)' → CJK title marker."""

    def latin_then_han(match: re.Match) -> str:
        words, han = match.group(1).split(), match.group(2)
        for size in range(len(words), 0, -1):
            candidate = " ".join(words[-size:])
            if _is_pinyin_of(candidate, han):
                ctx.aliases.append(candidate)
                prefix = " ".join(words[:-size])
                return f"{prefix} {BOUNDARY}{TITLE_OPEN}{han}{TITLE_CLOSE}{BOUNDARY} "
        return match.group(0)

    def han_then_latin(match: re.Match) -> str:
        han, latin = match.group(1), match.group(2)
        if _is_pinyin_of(latin, han):
            ctx.aliases.append(latin.strip())
            return f"{TITLE_OPEN}{han}{TITLE_CLOSE}"
        return match.group(0)

    text = re.sub(
        r"((?:[A-Za-z]+\s+){0,11}[A-Za-z]+)\s*\(\s*([㐀-鿿]+)\s*\)", latin_then_han, text
    )
    text = re.sub(r"([㐀-鿿]+)\s*\(\s*([^()]*[A-Za-z][^()]*)\s*\)", han_then_latin, text)
    return text


def _classify_bracket(kind: str, content: str, *, at_start: bool, after_han: bool, ctx: _Context) -> str:
    """Return the replacement text for one bracket occurrence."""
    inner = content.strip()
    if not inner:
        return f" {NOISE_MARK} "
    if _has_karaoke_word(inner):
        ctx.is_karaoke = True

    if kind in ("《", "『", "「", "“", "\""):
        if _is_noise_text(inner):
            return f" {BOUNDARY} "
        cjk_chars = len("".join(_CJK_RUN_RE.findall(inner)))
        if kind != "《" and (len(inner.split()) > 4 or cjk_chars > 8):
            return f" {BOUNDARY} "  # quoted lyric snippet
        return f" {BOUNDARY}{TITLE_OPEN}{inner}{TITLE_CLOSE}{BOUNDARY} "

    if kind == "【":
        if at_start or _is_noise_text(inner):
            return f" {BOUNDARY} "
        return f" {BOUNDARY}{TITLE_OPEN}{inner}{TITLE_CLOSE}{BOUNDARY} "

    if kind == "*":
        return f" {NOISE_MARK} "

    # ( ) [ ] 〈 〉
    feat = _FEAT_RE.match(inner)
    if feat:
        ctx.featured = ctx.featured or _strip_edge_noise(feat.group(1))
        return " "
    attribution = _BRACKET_ATTRIBUTION_RE.match(inner)
    if attribution:
        ctx.attribution_artist = _strip_edge_noise(attribution.group(1))
        return " "
    if _is_noise_text(inner):
        return f" {NOISE_MARK}{BOUNDARY if kind == '〈' else ''} "
    if _VARIANT_RE.search(inner):
        ctx.qualifiers.append(inner)
        return " "
    if after_han and re.search(r"[A-Za-z]", inner) and not _CJK_RE.search(inner):
        ctx.aliases.append(inner)  # English translation of the preceding CJK title
        return f"{TITLE_FLAG}{BOUNDARY}"
    if _looks_like_name(inner):
        ctx.name_candidates.append(inner)
        return f" {BOUNDARY if kind == '〈' else ''} "
    ctx.qualifiers.append(inner)
    return f" {BOUNDARY if kind == '〈' else ''} "


def _looks_like_name(text: str) -> bool:
    if _HAN_ONLY_RE.match(text):
        return 2 <= len(text) <= 4
    words = text.replace("&", " & ").split()
    real = [w for w in words if w != "&"]
    return 1 <= len(real) <= 5 and all(w[:1].isupper() for w in real if w[:1].isalpha())


def _process_brackets(text: str, ctx: _Context) -> str:
    previous = None
    while previous != text:
        previous = text

        def replace(match: re.Match) -> str:
            kind = next(k for k, g in zip(_BRACKET_KINDS, match.groups()) if g is not None)
            content = next(g for g in match.groups() if g is not None)
            before = text[: match.start()]
            at_start = not re.sub(rf"[\s{BOUNDARY}{NOISE_MARK}]", "", before)
            after_han = bool(re.search(r"[㐀-鿿]\s*$", before))
            return _classify_bracket(kind, content, at_start=at_start, after_han=after_han, ctx=ctx)

        text = _BRACKET_RE.sub(replace, text, count=1)
    return _STRAY_BRACKETS_RE.sub(" ", text)


# --------------------------------------------------------------------------- stage 3/4: segments


def _word_kind(word: str) -> str:
    tokens = _tokens(word)
    if not tokens:
        return "filler" if not re.search(r"\w", word) else "word"
    token = tokens[0].strip(".").replace("\u2019", "'")
    if token in _STRONG_NOISE_TOKENS or _CJK_NOISE_RE.fullmatch(token):
        return "strong"
    if token in _WEAK_NOISE_TOKENS:
        return "production" if token in {"video", "audio", "visualizer", "lyricvideo", "musicvideo"} else "weak"
    if token in _FILLER_TOKENS:
        return "filler"
    return "word"


def _strip_edge_noise(text: str) -> str:
    """Remove label runs at either end of a segment.

    A run is removed only when it holds a strong label (karaoke, official, lyrics,
    HD...) or a production word (video, audio), so titles such as "Some Song" or
    "Piano Man" keep their last word. Never empties the segment.
    """
    words = text.split()

    def run_length(sequence: list[str]) -> int:
        length, removable = 0, False
        for index, word in enumerate(sequence):
            kind = _word_kind(word)
            if kind == "word":
                break
            length = index + 1
            removable = removable or kind in {"strong", "production"}
        return length if removable else 0

    trailing = run_length(list(reversed(words)))
    if trailing and trailing < len(words):
        words = words[: len(words) - trailing]
    leading = run_length(words)
    if leading and leading < len(words):
        words = words[leading:]
    return " ".join(words).strip()


def _clean_segment(raw: str, ctx: _Context) -> Optional[_Segment]:
    noise_bracket = NOISE_MARK in raw
    performer = PERFORMER_MARK in raw
    text = raw.replace(NOISE_MARK, " ").replace(PERFORMER_MARK, " ")
    title_marker = False
    if TITLE_OPEN in text or TITLE_FLAG in text:
        title_marker = True
    text = re.sub(f"[{TITLE_OPEN}{TITLE_CLOSE}{TITLE_FLAG}]", " ", text)
    if _has_karaoke_word(text):
        ctx.is_karaoke = True

    attribution = _INLINE_ATTRIBUTION_RE.search(text)
    if attribution and not ctx.attribution_artist:
        ctx.attribution_artist = _strip_edge_noise(attribution.group(1))
        text = text[: attribution.start()]

    feat = _FEAT_RE.search(text)
    if feat:
        ctx.featured = ctx.featured or _strip_edge_noise(feat.group(1))
        text = text[: feat.start()]

    text = _CJK_NOISE_RE.sub(lambda m: " " if _CJK_RE.search(m.group(0)) or _CJK_RE.search(text) else m.group(0), text)
    text = _strip_edge_noise(text)
    text = " ".join(w for w in text.split() if _word_kind(w) != "strong")
    text = re.sub(r"^[\s,.:;!?+&/-]+|[\s,:;+&/-]+$", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text or not re.search(r"[^\W\d_]", text) or _is_noise_text(text):
        return None

    segment = _Segment(text=text, title_marker=title_marker, performer=performer, noise_bracket=noise_bracket)
    _split_bilingual(segment)
    return segment


def _split_bilingual(segment: _Segment) -> None:
    """'張宇 Phil Chang' → 張宇 (alias Phil Chang); '平凡之路 Ping fan zhi lu' → title marker."""
    runs = re.findall(rf"[{_CJK}][{_CJK}\s]*[{_CJK}]|[{_CJK}]|[^{_CJK}]+", segment.text)
    runs = [r.strip() for r in runs if r.strip()]
    if len(runs) != 2:
        return
    han = next((r for r in runs if _CJK_RE.search(r)), None)
    latin = next((r for r in runs if not _CJK_RE.search(r) and re.search(r"[A-Za-z]", r)), None)
    if not han or not latin:
        return
    if _is_pinyin_of(latin, han):
        segment.title_marker = True
        segment.reasons.append("pinyin-alias")
    segment.aliases.append(latin)
    segment.text = han


def _split_segments(text: str, ctx: _Context) -> list[_Segment]:
    label = _LEADING_LABEL_RE.match(text)
    if label and _is_noise_text(label.group(1)):
        text = text[label.end():]
    text = _PERFORMER_RE.sub(f"{PERFORMER_MARK}{BOUNDARY}", text)
    pieces = _SEPARATOR_RE.split(text)
    segments: list[_Segment] = []
    for piece in pieces:
        if piece is None:
            continue
        segment = _clean_segment(piece, ctx)
        if segment is not None:
            segments.append(segment)
    return segments


# --------------------------------------------------------------------------- stage 5: evidence


def _channel_name(channel: Optional[str]) -> tuple[Optional[str], bool]:
    """Return (artist-ish channel name, is_topic)."""
    if not channel or not channel.strip():
        return None, False
    value = unicodedata.normalize("NFKC", channel).strip()
    is_topic = bool(re.search(r"(?i)\s-\s*topic$", value))
    name = value
    previous = None
    while previous != name:
        previous = name
        name = _CHANNEL_SUFFIX_RE.sub("", name).strip(" :-")
    if is_topic and fold_key(name) in {"release", ""}:
        return None, False
    return name or None, is_topic


def _text_matches(segment_text: str, other: str) -> bool:
    a, b = fold_key(segment_text), fold_key(other)
    if not a or not b:
        return False
    if a == b:
        return True
    if _CJK_RE.search(segment_text) and len(a) >= 2 and (a in b or b in a):
        return True
    seg_tokens = {fold_key(t) for t in segment_text.split()} - {""}
    other_tokens = {fold_key(t) for t in re.split(r"[\s:|]+", other)} - {""}
    return bool(seg_tokens) and (seg_tokens <= other_tokens) and len(a) >= 3


def _matches_any(segment: _Segment, names: Iterable[str]) -> Optional[str]:
    for name in names:
        if _text_matches(segment.text, name) or any(_text_matches(alias, name) for alias in segment.aliases):
            return name
    return None


def _known_keys(known_artists: Optional[Iterable[str]]) -> dict[str, str]:
    """Map comparison key -> library artist name."""
    if not known_artists:
        return {}
    keys: dict[str, str] = {}
    for name in known_artists:
        key = fold_key(name)
        if len(key) >= 2:
            keys.setdefault(key, name)
    return keys


def _is_known(text: str, keys: dict[str, str]) -> bool:
    return bool(keys) and fold_key(text) in keys


def _channel_library_artist(channel: Optional[str], keys: dict[str, str]) -> Optional[str]:
    """A library artist named by whole words of the channel ('Miriam Yeung 楊千嬅 : MY LIVE TV')."""
    if not channel or not keys:
        return None
    words = re.findall(rf"[{_CJK}]+|[^\W\d_][\w'.&-]*", unicodedata.normalize("NFKC", channel))
    for size in range(min(4, len(words)), 0, -1):
        for start in range(len(words) - size + 1):
            key = fold_key(" ".join(words[start:start + size]))
            if key in keys:
                return keys[key]
    return None


def _cjk_surname_name(text: str) -> bool:
    if not _HAN_ONLY_RE.match(text):
        return False
    if text[:2] in _CJK_COMPOUND_SURNAMES:
        return 3 <= len(text) <= 4
    return 2 <= len(text) <= 3 and text[0] in _CJK_SURNAMES


def _has_mixed_case_words(text: str) -> bool:
    words = re.findall(r"(?<![\w'])[A-Za-z][\w']*", text)
    if len(words) < 2:
        return False
    lowered = [w for w in words if w[0].islower() and w.casefold() not in _LOWER_STOPWORDS]
    capital = [w for w in words if w[0].isupper()]
    return bool(lowered) and bool(capital)


def _score_segments(
    segments: list[_Segment],
    *,
    channel_name: Optional[str],
    artist_hint: Optional[str],
    known: dict[str, str],
) -> bool:
    """Assign artist/title scores. Returns True when strong evidence was used."""
    strong = False
    for index, segment in enumerate(segments):
        later_meaningful = index < len(segments) - 1
        if segment.title_marker:
            segment.title_score += 10
            segment.reasons.append("title-marker")
            strong = True
        if segment.performer:
            segment.artist_score += 10
            segment.reasons.append("performer")
            strong = True
        if artist_hint and _matches_any(segment, [artist_hint]):
            segment.artist_score += 10
            segment.reasons.append("artist-hint")
            strong = True
        if channel_name and _matches_any(segment, [channel_name]):
            segment.artist_score += 10
            segment.reasons.append("channel")
            strong = True
        if _is_known(segment.text, known) or any(_is_known(alias, known) for alias in segment.aliases):
            segment.artist_score += 10
            segment.reasons.append("library-artist")
            strong = True
        if segment.noise_bracket and later_meaningful:
            segment.title_score += 2
            segment.reasons.append("interior-noise")
        if _MULTI_ARTIST_RE.search(segment.text):
            segment.artist_score += 2
            segment.reasons.append("multi-artist")
        if _PRONOUN_RE.search(segment.text):
            segment.title_score += 2
            segment.reasons.append("pronoun")
        if _has_mixed_case_words(segment.text):
            segment.title_score += 2
            segment.reasons.append("lowercase-word")
        if _cjk_surname_name(segment.text):
            segment.artist_score += 1
            segment.reasons.append("cjk-surname")
        elif _HAN_ONLY_RE.match(segment.text) and len(segment.text) >= 5:
            segment.title_score += 1
            segment.reasons.append("cjk-long")
    return strong


# --------------------------------------------------------------------------- stage 6: CJK split


def _split_spaced_cjk(
    text: str, *, channel_name: Optional[str], artist_hint: Optional[str], known: dict[str, str]
) -> Optional[tuple[str, str, str]]:
    """Split '朴树 平凡之路' at a known/channel/hint artist. Returns (artist, title, reason)."""
    words = text.split()
    if len(words) < 2 or not all(_CJK_RE.search(w) for w in words):
        return None
    for size in range(1, len(words)):
        for artist_words, title_words in ((words[:size], words[size:]), (words[-size:], words[:-size])):
            artist = " ".join(artist_words)
            if artist_hint and _text_matches(artist, artist_hint):
                return artist, " ".join(title_words), "artist-hint"
            if channel_name and _text_matches(artist, channel_name):
                return artist, " ".join(title_words), "channel"
            if _is_known(artist, known):
                return artist, " ".join(title_words), "library-artist"
    return None


# --------------------------------------------------------------------------- public API


def parse_title(
    raw: str,
    *,
    channel: Optional[str] = None,
    artist_hint: Optional[str] = None,
    known_artists: Optional[Iterable[str]] = None,
) -> ParsedTitle:
    """Parse a noisy title into artist/title with a confidence level.

    ``channel`` is evidence only: it becomes the artist for ``"<Artist> - Topic"``
    uploads or when it matches a title segment, never otherwise.
    ``artist_hint`` is an explicit, trusted artist (e.g. typed by the user).
    ``known_artists`` are artist names already in the library.
    """
    hint = " ".join((artist_hint or "").split()) or None
    if not raw or not raw.strip():
        return ParsedTitle(title="", artist=hint, confidence=LOW, reasons=("empty",))

    ctx = _Context()
    channel_name, is_topic = _channel_name(channel)
    known = _known_keys(known_artists)

    text = _normalise(raw)
    text = _replace_pinyin_aliases(text, ctx)
    text = _process_brackets(text, ctx)
    segments = _split_segments(text, ctx)
    if not segments:
        fallback = " ".join(_STRAY_BRACKETS_RE.sub(" ", _normalise(raw)).replace(BOUNDARY, " ").split())
        return ParsedTitle(title=fallback, artist=hint, is_karaoke=ctx.is_karaoke, confidence=LOW, reasons=("unparsed",))

    strong = _score_segments(segments, channel_name=channel_name, artist_hint=hint, known=known)
    title_first_vendor = bool(channel) and any(v in fold_key(channel) for v in _TITLE_FIRST_CHANNELS)

    artist: Optional[str] = None
    title_segment: Optional[_Segment] = None
    reasons: list[str] = []
    confidence = LOW

    if len(segments) == 1:
        title_segment = segments[0]
        external = None
        if hint and not _matches_any(title_segment, [hint]):
            external, reason = hint, "artist-hint"
        elif is_topic and channel_name and not _matches_any(title_segment, [channel_name]):
            external, reason = channel_name, "topic-channel"
        elif ctx.attribution_artist:
            external, reason = ctx.attribution_artist, "attribution"
        else:
            channel_artist = _channel_library_artist(channel, known)
            if channel_artist and not _matches_any(title_segment, [channel_artist]):
                external, reason = channel_artist, "channel-library-artist"
        if external:
            artist, confidence = external, HIGH
            reasons.append(reason)
        else:
            split = _split_spaced_cjk(title_segment.text, channel_name=channel_name, artist_hint=hint, known=known)
            if split:
                artist, title_text, reason = split
                title_segment = _Segment(text=title_text)
                confidence = HIGH
                reasons.append(reason)
            elif len(ctx.name_candidates) == 1:
                artist, confidence = ctx.name_candidates[0], MEDIUM
                reasons.append("bracket-name")
            else:
                reasons.append("title-only")
    else:
        artist_segment, title_segment, oriented_by = _orient(segments, title_first_vendor)
        reasons.extend(oriented_by)
        artist = artist_segment.text
        if ctx.attribution_artist and not strong:
            artist = ctx.attribution_artist
            reasons.append("attribution")
            strong = True
        if hint and not _matches_any(artist_segment, [hint]):
            artist = hint
            reasons.append("artist-hint")
            strong = True
        if strong or "vendor-convention" in reasons:
            confidence = HIGH if strong else MEDIUM
        else:
            confidence = MEDIUM if len(segments) == 2 else LOW
        if ctx.attribution_artist is None and artist_segment.aliases:
            reasons.append("bilingual-artist")

    title = title_segment.text if title_segment else ""
    aliases = tuple(dict.fromkeys([*(title_segment.aliases if title_segment else []), *ctx.aliases]))
    if artist is None:
        confidence = LOW
    return ParsedTitle(
        title=title,
        artist=artist,
        featured=ctx.featured,
        qualifiers=tuple(ctx.qualifiers),
        title_aliases=tuple(a for a in aliases if a and a != title),
        is_karaoke=ctx.is_karaoke,
        confidence=confidence,
        reasons=tuple(dict.fromkeys(reasons + (title_segment.reasons if title_segment else []))),
    )


def _orient(segments: list[_Segment], title_first_vendor: bool) -> tuple[_Segment, _Segment, list[str]]:
    """Pick (artist, title) segments from two or more candidates."""
    title_marked = [s for s in segments if s.title_marker]
    if title_marked:
        title_segment = title_marked[0]
        others = [s for s in segments if s is not title_segment]
        artist_segment = max(others, key=lambda s: (s.artist_score - s.title_score, -segments.index(s)))
        return artist_segment, title_segment, ["title-marker"]

    strong_artist = [s for s in segments if s.artist_score >= 10]
    if strong_artist:
        artist_segment = max(strong_artist, key=lambda s: s.artist_score)
        others = [s for s in segments if s is not artist_segment]
        title_segment = max(others, key=lambda s: (s.title_score - s.artist_score, -segments.index(s)))
        return artist_segment, title_segment, artist_segment.reasons[:1]

    first, second = segments[0], segments[1]
    prior_first = 0 if title_first_vendor else 1
    prior_second = 3 if title_first_vendor else 0
    first_as_artist = prior_first + first.artist_score + second.title_score
    second_as_artist = prior_second + second.artist_score + first.title_score
    if second_as_artist > first_as_artist:
        reasons = ["vendor-convention"] if title_first_vendor else ["weak-evidence"]
        return second, first, reasons
    return first, second, ["artist-first"]
