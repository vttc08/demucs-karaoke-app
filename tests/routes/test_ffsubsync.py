import json
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

import pytest

from adapters.ffsubsync import FFSubsyncAdapter
from config import settings
from models import DemucsHealthResponse, MediaItem, ProcessingTask, QueueItem
from services.media_library_service import MediaLibraryService
from tests.routes import common
from tests.routes.common import TestingSessionLocal, authenticate_admin_client

client = common.client


LYRICS = json.dumps({"segments": [{
    "text": "Hello", "start": 1, "end": 2,
    "words": [{"word": "Hello", "start": 1, "end": 2}],
}]})


@pytest.fixture(autouse=True)
def configure_media(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "media_path", tmp_path)
    monkeypatch.setattr(settings, "cache_path", tmp_path / "cache")
    monkeypatch.setattr(FFSubsyncAdapter, "is_available", staticmethod(lambda: True))


@pytest.mark.parametrize(
    ("available", "lyrics", "warning"),
    [(True, LYRICS, None), (False, LYRICS, "ffsubsync_unavailable"),
     (True, '{"segments":[]}', "ffsubsync_requires_word_synced_json")],
)
def test_queue_ffsubsync(client, available, lyrics, warning):
    client.cookies.set("karaoke_guest_id", "sync-requester")
    with patch.object(FFSubsyncAdapter, "is_available", return_value=available):
        response = client.post("/api/queue/", json={
            "youtube_id": "abc123", "title": "Song", "is_karaoke": True,
            "lyrics_text": lyrics, "lyrics_format": "json", "ffsubsync_lyrics": True,
        })
    assert response.status_code == 200, response.text
    assert response.json()["ffsubsync_warning"] == warning
    assert response.json()["ffsubsync_lyrics"] is (warning is None)
    item_id = response.json()["id"]
    with patch("routes.queue.task_execution_coordinator.start"):
        started = client.post(f"/api/queue/{item_id}/process")
    assert started.status_code == 200, started.text
    with TestingSessionLocal() as db:
        row = db.get(QueueItem, item_id)
        assert row.requested_lyrics_ffsubsync is (warning is None)
        task = db.get(ProcessingTask, started.json()["task_id"])
        assert task.task_type == "queue_prepare"
        assert task.ffsubsync_lyrics is (warning is None)


@pytest.mark.parametrize("queued", [True, False])
def test_upload_sync_after_separation(client, queued):
    healthy = DemucsHealthResponse(api_url="http://demucs", healthy=True, detail="ok")
    with patch("routes.media_library.runtime_settings_service.get_demucs_health", return_value=healthy):
        response = client.post("/api/media/upload", data={
            "title": "Upload", "add_to_queue": queued, "is_karaoke": True,
            "lyrics_text": LYRICS, "lyrics_format": "json", "ffsubsync_lyrics": True, "align_lyrics": True,
        }, files={"file": ("song.mp4", b"video", "video/mp4")})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ffsubsync_lyrics"] is True
    assert payload["ffsubsync_warning"] is None
    with TestingSessionLocal() as db:
        task = db.get(ProcessingTask, payload["karaoke_task_id"])
        assert task.task_type == ("queue_prepare" if queued else "media_karaoke")
        assert task.ffsubsync_lyrics is True


def test_zip_upload_schedules_standalone_sync(client):
    bundle = BytesIO()
    with ZipFile(bundle, "w") as archive:
        archive.writestr("song.mp3", b"audio")
        archive.writestr("song.vocals.wav", b"vocals")
        archive.writestr("song.json", LYRICS)
    response = client.post("/api/media/upload", data={
        "title": "Upload", "add_to_queue": False, "ffsubsync_lyrics": True,
    }, files={"file": ("bundle.zip", bundle.getvalue(), "application/zip")})
    assert response.status_code == 200, response.text
    assert response.json()["ffsubsync_lyrics"] is True
    with TestingSessionLocal() as db:
        task = db.get(ProcessingTask, response.json()["karaoke_task_id"])
        assert task.task_type == "media_lyrics_ffsubsync"


@pytest.mark.parametrize(
    ("vocals", "available", "task_type", "warning"),
    [(True, True, "media_lyrics_ffsubsync", None), (False, True, "media_karaoke", None),
     (True, False, None, "ffsubsync_unavailable")],
)
def test_patch_selects_sync_task(client, vocals, available, task_type, warning):
    authenticate_admin_client(client)
    (settings.media_path / "song.mp4").write_bytes(b"video")
    (settings.media_path / "song.json").write_text(LYRICS, encoding="utf-8")
    if vocals:
        (settings.media_path / "song.vocals.wav").write_bytes(b"vocals")
    with TestingSessionLocal() as db:
        row = MediaItem(title="Song", media_path="/media/song.mp4", file_stem="song",
                        lyrics_path=None if vocals else "/media/song.json", missing=False,
                        vocals_path=None if vocals else "/media/song.vocals.wav")
        db.add(row)
        db.commit()
        media_id = row.id
        page_item = MediaLibraryService().list_media_items(db)[0]
        assert page_item["lyrics_is_word_synced_json"] is True
        assert page_item["has_vocals"] is vocals
    manifest = client.get(f"/api/media/{media_id}/files").json()
    assert manifest["lyrics_is_word_synced_json"] is True
    assert manifest["has_vocals"] is vocals
    healthy = DemucsHealthResponse(api_url="http://demucs", healthy=True, detail="ok")
    with (
        patch.object(FFSubsyncAdapter, "is_available", return_value=available),
        patch("routes.media_library.runtime_settings_service.get_demucs_health", return_value=healthy) as health,
    ):
        response = client.patch(f"/api/media/{media_id}", json={
            "title": "Song", "rename_on_disk": False, "is_karaoke": not vocals,
            "ffsubsync_lyrics": True,
        })
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ffsubsync_warning"] == warning
    assert payload["ffsubsync_lyrics"] is bool(task_type)
    assert health.called is (not vocals)
    with TestingSessionLocal() as db:
        tasks = db.query(ProcessingTask).all()
        assert [task.task_type for task in tasks] == ([task_type] if task_type else [])
        if warning:
            assert payload["summary"]["ffsubsync_warning"] == warning
        if tasks:
            assert tasks[0].ffsubsync_lyrics is True
            assert db.get(MediaItem, media_id).lyrics_path == "/media/song.json"

def test_upload_ignores_unavailable_sync(client):
    with patch.object(FFSubsyncAdapter, "is_available", return_value=False):
        response = client.post("/api/media/upload", data={
            "title": "Upload", "add_to_queue": False, "ffsubsync_lyrics": True,
            "lyrics_text": LYRICS, "lyrics_format": "json",
        }, files={"file": ("song.mp4", b"video", "video/mp4")})
    assert response.status_code == 200, response.text
    assert response.json()["ffsubsync_warning"] == "ffsubsync_unavailable"
    assert response.json()["ffsubsync_lyrics"] is False
    with TestingSessionLocal() as db:
        assert db.query(ProcessingTask).count() == 0


def test_upload_page_renders_sync_timing_toggle(client, monkeypatch):
    from routes.pages import templates

    monkeypatch.setitem(templates.env.globals, "ffsubsync_available", True)
    response = client.get("/upload")
    assert response.status_code == 200
    assert 'id="upload-lyrics-ffsubsync-toggle"' in response.text


def test_audio_upload_with_word_synced_lyrics_schedules_ffsubsync(client):
    healthy = DemucsHealthResponse(api_url="http://demucs", healthy=True, detail="ok")
    with patch("routes.media_library.runtime_settings_service.get_demucs_health", return_value=healthy), \
            patch("routes.media_library.task_execution_coordinator.start"):
        response = client.post("/api/media/upload", data={
            "title": "Upload", "add_to_queue": False, "is_karaoke": True,
            "lyrics_text": LYRICS, "lyrics_format": "json", "align_lyrics": False,
            "ffsubsync_lyrics": True,
        }, files={"file": ("song.mp3", b"audio", "audio/mpeg")})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ffsubsync_lyrics"] is True
    assert payload["ffsubsync_warning"] is None
    with TestingSessionLocal() as db:
        task = db.get(ProcessingTask, payload["karaoke_task_id"])
        assert task.task_type == "media_karaoke"
        assert task.ffsubsync_lyrics is True
