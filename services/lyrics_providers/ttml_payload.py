"""Map a provider's TTML recording to the selectable base and word upgrade."""
from models import MAX_INLINE_LYRICS_CHARS
from services.lyrics_types import InferredSong, LyricsAlternative, LyricsPayload
from services.ttml_parser import TTMLParseError, has_word_level_timing, ttml_to_lrc


def ttml_payload(provider: str, song: InferredSong, text: str, isrc: str | None = None) -> LyricsPayload | None:
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        lrc = ttml_to_lrc(text, song.duration)
    except TTMLParseError:
        return None
    if not lrc:
        return None
    alternatives = ()
    if len(text) <= MAX_INLINE_LYRICS_CHARS and has_word_level_timing(text):
        alternatives = (LyricsAlternative(text, "ttml", provider, True),)
    return LyricsPayload(
        lyrics=lrc, provider=provider, is_synced=True, inferred_song=song,
        provider_score=120, alternatives=alternatives, isrc=isrc,
    )
