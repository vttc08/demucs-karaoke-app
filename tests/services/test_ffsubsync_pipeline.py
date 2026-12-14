import asyncio
import json
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from config import settings
from models import Base, DemucsResponse, MediaItem, ProcessingTaskStatus, QueueItem
from services.karaoke_service import KaraokeService
from services.processing_task_service import processing_task_service


@pytest.fixture
def db_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


@pytest.mark.parametrize(
    "queued,sync_fails", [(False, False), (False, True), (True, False)]
)
def test_karaoke_task_syncs_json_after_installing_vocals(
    db_session, tmp_path, monkeypatch, queued, sync_fails
):
    monkeypatch.setattr(settings, "media_path", tmp_path)
    monkeypatch.setattr(settings, "cache_path", tmp_path / "cache")
    primary = tmp_path / "song.wav"
    primary.write_bytes(b"original")
    instrumental = tmp_path / "instrumental.wav"
    instrumental.write_bytes(b"instrumental")
    vocals = tmp_path / "vocals.wav"
    vocals.write_bytes(b"vocals")
    lyrics = tmp_path / "song.json"
    lyrics_text = json.dumps(
        {
            "segments": [
                {
                    "start": 0,
                    "end": 1,
                    "text": "hey",
                    "words": [{"word": "hey", "start": 0, "end": 1}],
                }
            ]
        }
    )
    lyrics.write_text(lyrics_text, encoding="utf-8")
    media = MediaItem(
        title="Song",
        file_stem="song",
        media_path="/media/song.wav",
        lyrics_path="/media/song.json",
        missing=False,
    )
    db_session.add(media)
    db_session.commit()
    if queued:
        item = QueueItem(
            media_id=media.id,
            position=1,
            requested_karaoke=True,
            requested_lyrics_ffsubsync=True,
            status="pending",
        )
        db_session.add(item)
        db_session.commit()
        task = processing_task_service.get_or_create_queue_task(db_session, item.id)
    else:
        task = processing_task_service.get_or_create_media_task(db_session, media.id)
        task.status = ProcessingTaskStatus.PROCESSING.value
        db_session.commit()
        active = processing_task_service.get_or_create_media_task(
            db_session, media.id, ffsubsync_lyrics=True
        )
        assert active.id == task.id
    assert task.ffsubsync_lyrics

    service = KaraokeService()
    monkeypatch.setattr(
        service.demucs_client,
        "health_check",
        Mock(return_value=SimpleNamespace(healthy=True)),
    )
    monkeypatch.setattr(
        service, "_prepare_karaoke_inputs", AsyncMock(return_value=(primary, primary))
    )
    monkeypatch.setattr(
        service,
        "_separate_vocals_with_retry",
        AsyncMock(
            return_value=DemucsResponse(
                job_id="song", no_vocals_path=str(instrumental), vocals_path=str(vocals)
            )
        ),
    )
    monkeypatch.setattr(service.demucs_client, "delete_job_artifacts", Mock())
    cancel = threading.Event()
    calls = []

    def sync(lyrics_path, vocals_path, *, cancel_event):
        calls.append((lyrics_path, vocals_path.read_bytes(), cancel_event))
        if sync_fails:
            raise RuntimeError("sync failed")
        return 0, 1

    monkeypatch.setattr("services.karaoke_service.sync_lyrics_json", sync)
    stages = AsyncMock(wraps=processing_task_service.set_stage)
    monkeypatch.setattr(processing_task_service, "set_stage", stages)
    asyncio.run(service.process_task(db_session, task.id, cancel_event=cancel))

    assert task.status == ProcessingTaskStatus.DONE.value
    assert primary.read_bytes() == b"instrumental"
    assert calls == [(lyrics, b"vocals", cancel)]
    assert stages.await_args.kwargs["stage"] == "ffsubsync"
    assert (
        stages.await_args.kwargs["progress_label_key"]
        == "task.syncing_lyrics_ffsubsync"
    )
    if sync_fails:
        assert lyrics.read_text(encoding="utf-8") == lyrics_text


def test_standalone_ffsubsync_failure_is_retryable(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "media_path", tmp_path)
    monkeypatch.setattr(settings, "cache_path", tmp_path / "cache")
    media = MediaItem(
        title="Song",
        file_stem="song",
        media_path="/media/song.wav",
        lyrics_path="/media/song.json",
        vocals_path="/media/song.vocals.wav",
        missing=False,
    )
    (tmp_path / "song.json").write_text("{}", encoding="utf-8")
    (tmp_path / "song.vocals.wav").write_bytes(b"vocals")
    db_session.add(media)
    db_session.commit()
    task = processing_task_service.get_or_create_media_lyrics_ffsubsync_task(
        db_session, media.id
    )
    assert (
        processing_task_service.get_or_create_media_lyrics_ffsubsync_task(
            db_session, media.id
        ).id
        == task.id
    )
    sync = Mock(side_effect=RuntimeError("sync failed"))
    monkeypatch.setattr("services.karaoke_service.sync_lyrics_json", sync)

    service = KaraokeService()
    asyncio.run(service.process_task(db_session, task.id))
    assert task.status == ProcessingTaskStatus.FAILED.value
    assert task.stage == "ffsubsync"
    assert task.last_error_summary == "sync failed"
    asyncio.run(processing_task_service.retry_task(db_session, task.id))
    sync.side_effect = None
    sync.return_value = (0, 1)
    asyncio.run(service.process_task(db_session, task.id))
    assert task.status == ProcessingTaskStatus.DONE.value
    assert sync.call_count == 2
