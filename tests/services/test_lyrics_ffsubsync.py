import asyncio
import json
import subprocess
import threading
from unittest.mock import MagicMock

import pytest

from adapters import ffsubsync
from services import lyrics_ffsubsync_service as service


def sample():
    return [{"start": 2.0, "end": 3.0, "text": "哈", "words": [
        {"word": "哈", "start": 2.1501, "end": 3.0}
    ]}, {"start": 4, "end": 5, "text": "", "words": []}]


def test_srt_round_trip_and_clamp():
    lines = service.build_offset_document(sample())
    srt = service.segments_to_srt(lines)
    assert "哈" in srt and "..." in srt
    srt = srt.replace("02,000", "06,000").replace("03,000", "06,250")
    result = service.apply_synced_srt(lines, srt)["segments"]
    assert result[0]["words"] == [{"word": "哈", "start": 6.15, "end": 6.25}]
    assert result[1] == sample()[1]
    with pytest.raises(ValueError, match="count"):
        service.apply_synced_srt(lines, "")


def test_adapter(monkeypatch, tmp_path):
    monkeypatch.setattr(ffsubsync.settings, "ffmpeg_path", "/opt/tools/ffmpeg")
    popen = MagicMock()
    process = popen.return_value.__enter__.return_value
    process.communicate.return_value = (None, "INFO offset seconds: ignored\n offset (seconds): -1.23")
    process.returncode = 0
    monkeypatch.setattr(ffsubsync.subprocess, "Popen", popen)
    audio, src, dest = (tmp_path / name for name in ["vocals.mp3", "in.srt", "out.srt"])
    adapter = ffsubsync.FFSubsyncAdapter()
    assert adapter.sync(audio, src, dest) == -1.23
    assert popen.call_args.args[0] == [
        "ffsubsync", str(audio), "-i", str(src), "-o", str(dest), "--ffmpeg-path", "/opt/tools"
    ]
    process.poll.return_value = None
    kill_group = MagicMock()
    monkeypatch.setattr(ffsubsync.os, "killpg", kill_group, raising=False)
    monkeypatch.setattr(ffsubsync.settings, "ffsubsync_timeout_seconds", 0)
    with pytest.raises(subprocess.TimeoutExpired):
        adapter.sync(audio, src, dest)
    if ffsubsync.os.name == "posix":
        kill_group.assert_called_once_with(process.pid, ffsubsync.signal.SIGKILL)
    else:
        process.terminate.assert_called_once()
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(asyncio.CancelledError):
        adapter.sync(audio, src, dest, cancel)


def test_sync_lyrics_json(monkeypatch, tmp_path):
    monkeypatch.setattr(service.settings, "cache_path", tmp_path / "cache")
    path = tmp_path / "song.json"
    original = json.dumps({"segments": sample()}).encode()
    path.write_bytes(original)

    def sync(self, vocals, src, dest, cancel_event=None):
        dest.write_text(src.read_text().replace("02,000", "02,500"))
        return 0.5

    monkeypatch.setattr(service.FFSubsyncAdapter, "sync", sync)
    assert service.lyrics_is_word_synced_json(path)
    for _ in range(2):
        assert service.sync_lyrics_json(path, tmp_path / "vocals") == (0.5, 2)
        assert json.loads(path.read_bytes())["segments"][0]["words"][0]["start"] == 2.65
        assert (tmp_path / "cache/lyrics_ffsubsync/song.original.json").read_bytes() == original
        assert not any(item.is_dir() for item in (tmp_path / "cache/lyrics_ffsubsync").iterdir())

    prior = path.read_bytes()
    def bad_sync(self, vocals, src, dest, cancel_event=None):
        dest.write_text("")

    monkeypatch.setattr(service.FFSubsyncAdapter, "sync", bad_sync)
    with pytest.raises(ValueError):
        service.sync_lyrics_json(path, tmp_path / "vocals")
    assert path.read_bytes() == prior
    assert not any(item.is_dir() for item in (tmp_path / "cache/lyrics_ffsubsync").iterdir())


@pytest.mark.parametrize("value", [None, [], {}, {"segments": [{"start": 0, "end": 1}]},
                                   {"segments": [{"start": 0, "end": 1, "words": ["bad"]}]}])
def test_rejects_unusable_lyrics(tmp_path, value):
    path = tmp_path / "song.json"
    path.write_text(json.dumps(value))
    assert not service.lyrics_is_word_synced_json(path)


def test_srt_preserves_unsorted_lines_and_ass_like_text():
    lines = [{"start": 4, "end": 5, "text": r"{\p1}m 0 0 l 5 5"},
             {"start": 1, "end": 2, "text": r"{\i1}"}]
    offsets = service.build_offset_document(lines)
    result = service.apply_synced_srt(offsets, service.segments_to_srt(lines))
    assert [line["start"] for line in result["segments"]] == [4, 1]
    assert [line["text"] for line in result["segments"]] == [line["text"] for line in lines]
