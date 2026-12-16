"""Rewrap of word-timed lyric segments shared by the editor and sidecar save path."""
import json

from services.lyrics_line_wrap import rewrap_lyrics_json, rewrap_segments


def _words(tokens, start=1.0, step=0.5):
    return [
        {"word": token, "start": round(start + index * step, 3), "end": round(start + (index + 1) * step, 3)}
        for index, token in enumerate(tokens)
    ]


def _segment(tokens, start=1.0, joiner=" "):
    words = _words(tokens, start=start)
    return {"start": words[0]["start"], "end": words[-1]["end"], "text": joiner.join(tokens), "words": words}


def test_rewrap_segments_splits_long_english_line_and_keeps_word_timings():
    tokens = ["I", "know", "that", "the", "bar", "closes", "at", "eleven", "tonight"]
    segment = _segment(tokens)

    rewrapped = rewrap_segments([segment], max_line_length=20, max_line_length_cjk=12)

    assert len(rewrapped) > 1
    assert all(len(line["text"]) <= 20 for line in rewrapped)
    assert [word for line in rewrapped for word in line["words"]] == segment["words"]
    for line in rewrapped:
        assert line["start"] == line["words"][0]["start"]
        assert line["end"] == line["words"][-1]["end"]


def test_rewrap_segments_splits_cjk_line_with_per_character_words():
    tokens = list("我们一起唱歌到天亮不要停下来")
    segment = _segment(tokens, joiner="")

    rewrapped = rewrap_segments([segment], max_line_length=36, max_line_length_cjk=6)

    assert len(rewrapped) > 1
    assert all(len(line["text"]) <= 6 for line in rewrapped)
    assert "".join(line["text"] for line in rewrapped) == "".join(tokens)
    assert [word for line in rewrapped for word in line["words"]] == segment["words"]


def test_rewrap_segments_keeps_short_lines_unchanged():
    segments = [_segment(["Hello", "there"], start=1.0), _segment(["Bye", "now"], start=3.0)]

    rewrapped = rewrap_segments(segments, max_line_length=36, max_line_length_cjk=12)

    assert [line["text"] for line in rewrapped] == ["Hello there", "Bye now"]
    assert [line["words"] for line in rewrapped] == [segment["words"] for segment in segments]


def test_rewrap_lyrics_json_returns_input_when_there_are_no_segments():
    document = json.dumps({"segments": []})

    assert rewrap_lyrics_json(document, max_line_length=10, max_line_length_cjk=5) == document
