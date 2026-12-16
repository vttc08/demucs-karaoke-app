from .common import *


TTML_SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<tt xmlns="http://www.w3.org/ns/ttml" xmlns:itunes="http://music.apple.com/lyrics">
  <body>
    <div itunes:song-part="Verse">
      <p begin="00:00:15.053" end="00:00:20.562">
        <span begin="00:00:15.053" end="00:00:15.522">I </span>
        <span begin="00:00:15.522" end="00:00:16.021">know </span>
        <span begin="00:00:16.021" end="00:00:16.437">that </span>
        <span begin="00:00:16.437" end="00:00:16.704">the </span>
        <span begin="00:00:16.704" end="00:00:17.104">bar </span>
        <span begin="00:00:17.104" end="00:00:17.789">closes </span>
        <span begin="00:00:17.789" end="00:00:18.256">at </span>
        <span begin="00:00:18.256" end="00:00:20.562">11</span>
      </p>
    </div>
  </body>
</tt>
"""


def test_upload_page_loads(client):
    """Test upload page renders with queue toggle and infer button."""
    response = client.get("/upload")
    assert response.status_code == 200
    assert "Upload" in response.text
    assert 'id="add-to-queue" type="checkbox"' in response.text
    assert "Add to queue" in response.text
    assert 'id="artist-name"' in response.text
    assert "(optional)" in response.text
    assert not re.search(r'<input[^>]*id="artist-name"[^>]*required', response.text)
    assert 'id="infer-metadata-btn"' in response.text
    assert 'id="upload-autopilot-btn"' in response.text
    assert 'href="/help/tasks/create-ai-karaoke/#create-karaoke-from-uploaded-files"' in response.text
    assert "Infer from filename" in response.text
    assert 'accept=".mp3,.mp4,.webm,.mkv,.mov,.avi,.m4v,.zip"' in response.text
    assert 'accept=".lrc,.txt,.json,.ttml"' in response.text
    assert 'id="upload-lyrics-whisperx-language-code"' in response.text
    assert 'id="lyrics-process-lines-toggle"' in response.text
    assert 'id="lyrics-max-line-length"' in response.text
    assert 'id="lyrics-max-line-length-cjk"' in response.text


def test_upload_rejects_blank_title(client):
    response = client.post(
        "/api/media/upload",
        data={"title": "   ", "add_to_queue": "false"},
        files={"file": ("blank.mp3", b"audio", "audio/mpeg")},
    )

    assert response.status_code == 400


def test_upload_rejects_media_over_configured_limit(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "media_path", tmp_path)
    monkeypatch.setattr(settings, "max_upload_bytes", 3)
    monkeypatch.setattr(settings, "upload_min_free_bytes", 0)

    response = client.post(
        "/api/media/upload",
        data={"title": "Too Large", "add_to_queue": "false"},
        files={"file": ("large.mp3", b"four", "audio/mpeg")},
    )

    assert response.status_code == 413
    assert list(tmp_path.iterdir()) == []


def test_zip_upload_rejects_unsafe_compression_ratio(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "media_path", tmp_path)
    monkeypatch.setattr(settings, "max_upload_bytes", 2 * 1024 * 1024)
    monkeypatch.setattr(settings, "upload_min_free_bytes", 0)
    archive_bytes = BytesIO()
    with zipfile.ZipFile(archive_bytes, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("compressed.mp3", b"0" * (1024 * 1024))

    response = client.post(
        "/api/media/upload",
        data={"title": "Compressed", "add_to_queue": "false"},
        files={"file": ("compressed.zip", archive_bytes.getvalue(), "application/zip")},
    )

    assert response.status_code == 400

def test_upload_media_saves_file_and_queues_item(client, tmp_path):
    """Uploaded media should be saved, catalogued, and queued when requested."""
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)

        healthy = DemucsHealthResponse(api_url="http://demucs", healthy=True, detail="ok")
        with (
            patch("routes.media_library.manager.broadcast_queue_item_added", new=AsyncMock()),
            patch(
                "routes.media_library.runtime_settings_service.get_demucs_health",
                return_value=healthy,
            ),
        ):
            response = client.post(
                "/api/media/upload",
                data={
                    "title": "Upload Song",
                    "artist": "Upload Artist",
                    "add_to_queue": "true",
                },
                files={"file": ("upload-song.mp4", b"video-bytes", "video/mp4")},
            )

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "ok"
        assert payload["queued"] is True
        assert payload["queue_item_id"] is not None

        saved_file = settings.media_path / payload["filename"]
        assert saved_file.exists()

        with TestingSessionLocal() as db:
            media_item = db.query(MediaItem).filter(MediaItem.id == payload["media_id"]).first()
            assert media_item is not None
            assert media_item.title == "Upload Song"
            assert media_item.artist == "Upload Artist"
            assert media_item.media_path == f"/media/{payload['filename']}"

            queue_item = db.query(QueueItem).filter(QueueItem.id == payload["queue_item_id"]).first()
            assert queue_item is not None
            assert queue_item.media_id == media_item.id
            assert queue_item.requested_karaoke is False
    finally:
        settings.media_path = original_media

def test_upload_media_persists_lyrics_and_queue_karaoke_flag(client, tmp_path):
    """Uploaded lyrics should persist as a sidecar and queued uploads can request karaoke."""
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        settings.cache_path.mkdir(parents=True, exist_ok=True)

        healthy = DemucsHealthResponse(api_url="http://demucs", healthy=True, detail="ok")
        with (
            patch("routes.media_library.manager.broadcast_queue_item_added", new=AsyncMock()),
            patch(
                "routes.media_library.runtime_settings_service.get_demucs_health",
                return_value=healthy,
            ),
        ):
            response = client.post(
                "/api/media/upload",
                data={
                    "title": "Upload Lyrics",
                    "artist": "Upload Artist",
                    "add_to_queue": "true",
                    "is_karaoke": "true",
                    "lyrics_text": "[00:01.00]Uploaded line",
                    "lyrics_format": "lrc",
                },
                files={"file": ("upload-lyrics.mp4", b"video-bytes", "video/mp4")},
            )

        assert response.status_code == 200
        payload = response.json()
        expected_stem = build_media_stem("Upload Lyrics", "Upload Artist")
        assert payload["lyrics_path"] == f"/media/{expected_stem}.lrc"
        assert payload["karaoke_started"] is True
        assert isinstance(payload["karaoke_task_id"], int)
        assert (settings.media_path / f"{expected_stem}.lrc").read_text(
            encoding="utf-8"
        ) == "[00:01.00]Uploaded line"

        with TestingSessionLocal() as db:
            queue_item = db.query(QueueItem).filter(QueueItem.id == payload["queue_item_id"]).first()
            assert queue_item is not None
            assert queue_item.requested_karaoke is True
            assert queue_item.media.lyrics_path == f"/media/{expected_stem}.lrc"
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache

def test_upload_media_alignment_request_marks_queue_item(client, tmp_path):
    """Queued uploads can request separation plus WhisperX lyrics alignment."""
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        settings.cache_path.mkdir(parents=True, exist_ok=True)

        healthy = DemucsHealthResponse(api_url="http://demucs", healthy=True, detail="ok")
        with (
            patch("routes.media_library.manager.broadcast_queue_item_added", new=AsyncMock()),
            patch(
                "routes.media_library.runtime_settings_service.get_demucs_health",
                return_value=healthy,
            ),
        ):
            response = client.post(
                "/api/media/upload",
                data={
                    "title": "Align Upload",
                    "artist": "Upload Artist",
                    "add_to_queue": "true",
                    "align_lyrics": "true",
                    "process_lyrics_lines": "true",
                    "max_line_length": "40",
                    "max_line_length_cjk": "14",
                    "lyrics_text": "[00:01.00]Uploaded line",
                    "lyrics_format": "lrc",
                    "whisperx_align_language_override": "JA",
                },
                files={"file": ("align-upload.mp4", b"video-bytes", "video/mp4")},
            )

        assert response.status_code == 200
        payload = response.json()
        expected_stem = build_media_stem("Align Upload", "Upload Artist")
        assert payload["karaoke_started"] is True
        assert payload["lyrics_path"] == f"/media/{expected_stem}.lrc"

        with TestingSessionLocal() as db:
            queue_item = db.query(QueueItem).filter(QueueItem.id == payload["queue_item_id"]).first()
            assert queue_item is not None
            assert queue_item.requested_karaoke is True
            assert queue_item.requested_lyrics_alignment is True
            assert queue_item.whisperx_align_language_override == "ja"
            assert queue_item.process_lyrics_lines is True
            assert queue_item.max_line_length == 40
            assert queue_item.max_line_length_cjk == 14
            assert queue_item.media.lyrics_path == f"/media/{expected_stem}.lrc"
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache


def test_upload_media_ttml_input_converts_to_json_and_skips_alignment(client, tmp_path):
    """TTML input should be converted to JSON and skip WhisperX alignment."""
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        settings.cache_path.mkdir(parents=True, exist_ok=True)

        healthy = DemucsHealthResponse(api_url="http://demucs", healthy=True, detail="ok")
        with (
            patch("routes.media_library.manager.broadcast_queue_item_added", new=AsyncMock()),
            patch(
                "routes.media_library.runtime_settings_service.get_demucs_health",
                return_value=healthy,
            ),
            patch("routes.media_library.task_execution_coordinator.start") as mock_start,
        ):
            response = client.post(
                "/api/media/upload",
                data={
                    "title": "TTML Upload",
                    "artist": "Upload Artist",
                    "add_to_queue": "true",
                    "is_karaoke": "true",
                    "align_lyrics": "true",
                    "lyrics_text": TTML_SAMPLE,
                    "lyrics_format": "ttml",
                },
                files={"file": ("ttml-upload.mp4", b"video-bytes", "video/mp4")},
            )

        assert response.status_code == 200
        payload = response.json()
        expected_stem = build_media_stem("TTML Upload", "Upload Artist")
        assert payload["lyrics_path"] == f"/media/{expected_stem}.json"
        assert payload["karaoke_started"] is True
        mock_start.assert_called()
        saved_payload = json.loads((settings.media_path / f"{expected_stem}.json").read_text(encoding="utf-8"))
        assert saved_payload["segments"][0]["text"] == "I know that the bar closes at 11"

        with TestingSessionLocal() as db:
            queue_item = db.query(QueueItem).filter(QueueItem.id == payload["queue_item_id"]).first()
            assert queue_item is not None
            assert queue_item.requested_karaoke is True
            assert queue_item.requested_lyrics_alignment is False
            assert queue_item.media.lyrics_path == f"/media/{expected_stem}.json"
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache

def test_upload_media_ttml_input_rewraps_lines_when_requested(client, tmp_path, monkeypatch):
    """Word-timed TTML uploads honor the rewrap setting even though WhisperX is skipped."""
    monkeypatch.setattr(settings, "media_path", tmp_path / "media")
    monkeypatch.setattr(settings, "cache_path", tmp_path / "cache")
    settings.media_path.mkdir(parents=True, exist_ok=True)
    settings.cache_path.mkdir(parents=True, exist_ok=True)

    response = client.post(
        "/api/media/upload",
        data={
            "title": "TTML Rewrap",
            "artist": "Upload Artist",
            "add_to_queue": "false",
            "is_karaoke": "false",
            "lyrics_text": TTML_SAMPLE,
            "lyrics_format": "ttml",
            "process_lyrics_lines": "true",
            "max_line_length": "16",
            "max_line_length_cjk": "12",
        },
        files={"file": ("ttml-rewrap.mp4", b"video-bytes", "video/mp4")},
    )

    assert response.status_code == 200
    expected_stem = build_media_stem("TTML Rewrap", "Upload Artist")
    segments = json.loads((settings.media_path / f"{expected_stem}.json").read_text(encoding="utf-8"))["segments"]
    assert len(segments) > 1
    assert all(len(segment["text"]) <= 16 for segment in segments)
    assert " ".join(segment["text"] for segment in segments) == "I know that the bar closes at 11"


def test_upload_media_alignment_rejects_json_lyrics(client, tmp_path):
    """WhisperX alignment requests require plain text or LRC input."""
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        response = client.post(
            "/api/media/upload",
            data={
                "title": "JSON Align",
                "add_to_queue": "false",
                "align_lyrics": "true",
                "lyrics_text": '[{"time":1.0,"text":"Hello"}]',
                "lyrics_format": "json",
            },
            files={"file": ("json-align.mp4", b"video-bytes", "video/mp4")},
        )

        assert response.status_code == 400
        assert "plain text or LRC" in response.json()["detail"]
    finally:
        settings.media_path = original_media

def test_upload_media_standalone_alignment_stores_whisperx_override(client, tmp_path):
    """Standalone upload alignment tasks should keep the per-submission language override."""
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        settings.cache_path.mkdir(parents=True, exist_ok=True)

        healthy = DemucsHealthResponse(api_url="http://demucs", healthy=True, detail="ok")
        with (
            patch(
                "routes.media_library.runtime_settings_service.get_demucs_health",
                return_value=healthy,
            ),
            patch("routes.media_library.task_execution_coordinator.start") as mock_start,
        ):
            response = client.post(
                "/api/media/upload",
                data={
                    "title": "Standalone Align",
                    "add_to_queue": "false",
                    "align_lyrics": "true",
                    "process_lyrics_lines": "true",
                    "max_line_length": "44",
                    "max_line_length_cjk": "16",
                    "lyrics_text": "Plain line",
                    "lyrics_format": "txt",
                    "whisperx_align_language_override": "ZH",
                },
                files={"file": ("standalone-align.mp3", b"audio-bytes", "audio/mpeg")},
            )

        assert response.status_code == 200
        payload = response.json()
        assert payload["queued"] is False
        assert payload["karaoke_started"] is True
        mock_start.assert_called_once_with(payload["karaoke_task_id"])
        with TestingSessionLocal() as db:
            task = db.query(ProcessingTask).filter(
                ProcessingTask.id == payload["karaoke_task_id"]
            ).one()
            assert task.task_type == "media_karaoke_align"
            assert task.whisperx_align_language_override == "zh"
            assert task.process_lyrics_lines is True
            assert task.max_line_length == 44
            assert task.max_line_length_cjk == 16
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache

def test_upload_media_persists_json_lyrics_sidecar(client, tmp_path):
    """Uploaded WhisperX JSON should persist as a reusable sidecar."""
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        settings.cache_path.mkdir(parents=True, exist_ok=True)

        healthy = DemucsHealthResponse(api_url="http://demucs", healthy=True, detail="ok")
        with (
            patch("routes.media_library.manager.broadcast_queue_item_added", new=AsyncMock()),
            patch(
                "routes.media_library.runtime_settings_service.get_demucs_health",
                return_value=healthy,
            ),
        ):
            response = client.post(
                "/api/media/upload",
                data={
                    "title": "Upload JSON Lyrics",
                    "artist": "Upload Artist",
                    "add_to_queue": "false",
                    "lyrics_text": '[{"time":1.0,"text":"Hello"}]',
                    "lyrics_format": "json",
                },
                files={"file": ("upload-json.mp4", b"video-bytes", "video/mp4")},
            )

        assert response.status_code == 200
        payload = response.json()
        expected_stem = build_media_stem("Upload JSON Lyrics", "Upload Artist")
        assert payload["lyrics_path"] == f"/media/{expected_stem}.json"
        assert (settings.media_path / f"{expected_stem}.json").read_text(
            encoding="utf-8"
        ) == '[{"time":1.0,"text":"Hello"}]'

        with TestingSessionLocal() as db:
            media_item = db.query(MediaItem).filter(MediaItem.id == payload["media_id"]).first()
            assert media_item is not None
            assert media_item.lyrics_path == f"/media/{expected_stem}.json"
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache

def test_upload_media_starts_media_karaoke_task_without_queue(client, tmp_path):
    """AI uploads should create a media task when Add to queue is disabled."""
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        healthy = DemucsHealthResponse(api_url="http://demucs", healthy=True, detail="ok")

        with (
            patch(
                "routes.media_library.runtime_settings_service.get_demucs_health",
                return_value=healthy,
            ),
            patch("routes.media_library.task_execution_coordinator.start") as mock_start,
        ):
            response = client.post(
                "/api/media/upload",
                data={
                    "title": "Standalone Karaoke",
                    "add_to_queue": "false",
                    "is_karaoke": "true",
                },
                files={"file": ("standalone.mp3", b"audio-bytes", "audio/mpeg")},
            )

        assert response.status_code == 200
        payload = response.json()
        assert payload["queued"] is False
        assert payload["karaoke_started"] is True
        assert isinstance(payload["karaoke_task_id"], int)
        mock_start.assert_called_once_with(payload["karaoke_task_id"])
        with TestingSessionLocal() as db:
            task = db.query(ProcessingTask).filter(
                ProcessingTask.id == payload["karaoke_task_id"]
            ).one()
            assert task.task_type == "media_karaoke"
            assert task.target_media_item_id == payload["media_id"]
    finally:
        settings.media_path = original_media

def test_upload_media_offline_saves_and_queues_without_karaoke(client, tmp_path):
    """A late Demucs outage should preserve the upload and queue the original media."""
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        offline = DemucsHealthResponse(
            api_url="http://demucs",
            healthy=False,
            detail="connection refused",
        )

        with (
            patch("routes.media_library.manager.broadcast_queue_item_added", new=AsyncMock()),
            patch(
                "routes.media_library.runtime_settings_service.get_demucs_health",
                return_value=offline,
            ),
            patch("routes.media_library.task_execution_coordinator.start") as mock_start,
        ):
            response = client.post(
                "/api/media/upload",
                data={
                    "title": "Offline Upload",
                    "add_to_queue": "true",
                    "is_karaoke": "true",
                },
                files={"file": ("offline.mp4", b"video-bytes", "video/mp4")},
            )

        assert response.status_code == 200
        payload = response.json()
        assert payload["karaoke_requested"] is True
        assert payload["karaoke_started"] is False
        assert payload["karaoke_task_id"] is None
        assert payload["karaoke_warning"] == "demucs_offline"
        assert (settings.media_path / payload["filename"]).exists()
        mock_start.assert_called_once()

        with TestingSessionLocal() as db:
            queue_item = db.query(QueueItem).filter(
                QueueItem.id == payload["queue_item_id"]
            ).one()
            assert queue_item.requested_karaoke is False
    finally:
        settings.media_path = original_media

def test_upload_media_generates_thumbnail_for_mp3(client, tmp_path):
    """Uploaded MP3 files should trigger thumbnail generation immediately."""
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)

        with patch("routes.media_library.manager.broadcast_queue_item_added", new=AsyncMock()):
            with patch("routes.media_library.media_thumbnail_service.ensure_thumbnail_for_media_file") as mock_thumb:
                response = client.post(
                    "/api/media/upload",
                    data={
                        "title": "Audio Upload",
                        "artist": "Album Artist",
                        "add_to_queue": "false",
                    },
                    files={"file": ("audio-upload.mp3", b"audio-bytes", "audio/mpeg")},
                )

        assert response.status_code == 200
        payload = response.json()
        mock_thumb.assert_called_once_with(settings.media_path / payload["filename"])
    finally:
        settings.media_path = original_media

@pytest.mark.parametrize(
    "filename",
    ["upload-song.webm", "upload-song.mkv", "upload-song.mov", "upload-song.avi", "upload-song.m4v"],
)
def test_upload_media_supports_common_video_formats(client, tmp_path, filename):
    """Common video uploads should be accepted and catalogued."""
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)

        with patch("routes.media_library.manager.broadcast_queue_item_added", new=AsyncMock()):
            response = client.post(
                "/api/media/upload",
                data={
                    "title": "Video Upload",
                    "artist": "",
                    "add_to_queue": "false",
                },
                files={"file": (filename, b"video-bytes", "video/mp4")},
            )

        assert response.status_code == 200
        payload = response.json()
        assert payload["queued"] is False
        saved_file = settings.media_path / payload["filename"]
        assert saved_file.exists()
        assert saved_file.name.endswith(Path(filename).suffix)
    finally:
        settings.media_path = original_media


def test_upload_media_imports_zip_bundle_with_sidecars(client, tmp_path):
    """ZIP uploads should import one main file plus matching sidecars."""
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        settings.cache_path.mkdir(parents=True, exist_ok=True)

        archive_bytes = BytesIO()
        with zipfile.ZipFile(archive_bytes, mode="w", compression=zipfile.ZIP_STORED) as archive:
            archive.writestr("zip-bundle.mp3", b"audio-bytes")
            archive.writestr("zip-bundle.vocals.wav", b"vocals-bytes")
            archive.writestr("zip-bundle.lrc", b"[00:01.00]zip")
            archive.writestr("zip-bundle.jpg", b"thumb-bytes")
            archive.writestr("__MACOSX/._ignored", b"ignored")
            archive.writestr("nested/ignored.txt", b"ignored")
            archive.writestr("random.exe", b"ignored")

        with patch("routes.media_library.manager.broadcast_queue_item_added", new=AsyncMock()):
            response = client.post(
                "/api/media/upload",
                data={
                    "title": "Zip Import",
                    "artist": "Bundle Artist",
                    "add_to_queue": "false",
                    "is_karaoke": "true",
                    "lyrics_text": "[00:02.00]Ignored",
                    "lyrics_format": "lrc",
                    "align_lyrics": "true",
                },
                files={
                    "file": ("bundle.zip", archive_bytes.getvalue(), "application/zip"),
                },
            )

        assert response.status_code == 200
        payload = response.json()
        assert payload["queued"] is False
        assert payload["karaoke_requested"] is False
        assert payload["karaoke_started"] is False
        assert payload["filename"] == "zip-bundle.mp3"

        main_file = settings.media_path / "zip-bundle.mp3"
        vocals_file = settings.media_path / "zip-bundle.vocals.wav"
        lyrics_file = settings.media_path / "zip-bundle.lrc"
        thumb_file = settings.media_path / "zip-bundle.jpg"
        assert main_file.exists()
        assert vocals_file.exists()
        assert lyrics_file.exists()
        assert thumb_file.exists()
        assert main_file.read_bytes() == b"audio-bytes"
        assert vocals_file.read_bytes() == b"vocals-bytes"
        assert lyrics_file.read_text(encoding="utf-8") == "[00:01.00]zip"
        assert thumb_file.read_bytes() == b"thumb-bytes"

        with TestingSessionLocal() as db:
            media_item = db.query(MediaItem).filter(MediaItem.id == payload["media_id"]).first()
            assert media_item is not None
            assert media_item.media_path == "/media/zip-bundle.mp3"
            assert media_item.vocals_path == "/media/zip-bundle.vocals.wav"
            assert media_item.lyrics_path == "/media/zip-bundle.lrc"
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache


def test_upload_media_imports_zip_bundle_with_cdg_sidecar(client, tmp_path):
    """ZIP uploads should treat CDG graphics as lyrics sidecars."""
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)

        archive_bytes = BytesIO()
        with zipfile.ZipFile(archive_bytes, mode="w", compression=zipfile.ZIP_STORED) as archive:
            archive.writestr("mp3g-track.mp3", b"audio-bytes")
            archive.writestr("mp3g-track.vocals.wav", b"vocals-bytes")
            archive.writestr("mp3g-track.CDG", b"cdg-bytes")

        response = client.post(
            "/api/media/upload",
            data={
                "title": "CDG Zip Import",
                "artist": "Bundle Artist",
                "add_to_queue": "false",
            },
            files={
                "file": ("bundle.zip", archive_bytes.getvalue(), "application/zip"),
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["filename"] == "mp3g-track.mp3"

        main_file = settings.media_path / "mp3g-track.mp3"
        vocals_file = settings.media_path / "mp3g-track.vocals.wav"
        lyrics_file = settings.media_path / "mp3g-track.cdg"
        assert main_file.exists()
        assert vocals_file.exists()
        assert lyrics_file.exists()
        assert lyrics_file.read_bytes() == b"cdg-bytes"

        with TestingSessionLocal() as db:
            media_item = db.query(MediaItem).filter(MediaItem.id == payload["media_id"]).first()
            assert media_item is not None
            assert media_item.media_path == "/media/mp3g-track.mp3"
            assert media_item.vocals_path == "/media/mp3g-track.vocals.wav"
            assert media_item.lyrics_path == "/media/mp3g-track.cdg"
    finally:
        settings.media_path = original_media


def test_upload_media_rejects_zip_without_main_media(client, tmp_path):
    """ZIP imports must include one audio or video file."""
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)

        archive_bytes = BytesIO()
        with zipfile.ZipFile(archive_bytes, mode="w", compression=zipfile.ZIP_STORED) as archive:
            archive.writestr("notes.txt", b"ignored")
            archive.writestr("__MACOSX/._ignored", b"ignored")

        response = client.post(
            "/api/media/upload",
            data={
                "title": "Broken Zip",
                "add_to_queue": "false",
            },
            files={
                "file": ("broken.zip", archive_bytes.getvalue(), "application/zip"),
            },
        )

        assert response.status_code == 400
        assert "main audio or video file" in response.json()["detail"]
    finally:
        settings.media_path = original_media


def test_upload_media_rejects_zip_with_multiple_main_media_files(client, tmp_path):
    """ZIP imports should reject bundles with more than one main media file."""
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)

        archive_bytes = BytesIO()
        with zipfile.ZipFile(archive_bytes, mode="w", compression=zipfile.ZIP_STORED) as archive:
            archive.writestr("alpha.mp4", b"video-bytes")
            archive.writestr("beta.mp3", b"audio-bytes")

        response = client.post(
            "/api/media/upload",
            data={
                "title": "Broken Zip",
                "add_to_queue": "false",
            },
            files={
                "file": ("broken.zip", archive_bytes.getvalue(), "application/zip"),
            },
        )

        assert response.status_code == 400
        assert "exactly one main audio or video file" in response.json()["detail"]
    finally:
        settings.media_path = original_media

def test_media_management_page_loads(client):
    """Test media management page renders."""
    response = client.get("/media")
    assert response.status_code == 200
    assert b"Media" in response.content
    assert b"Manage Existing Media" in response.content
    assert 'href="/help/features/media-page/#highlights"' in response.text


def test_media_management_page_loads_with_media_id_query_param(client):
    """Media page should tolerate deep-link query params without breaking render."""
    authenticate_admin_client(client)
    response = client.get("/media?media_id=42")
    assert response.status_code == 200
    assert b"Media" in response.content
    assert b'id="media-edit-modal"' in response.content
    assert b"/static/media_management.js" in response.content
    assert 'href="/help/tasks/create-ai-karaoke/#modify-existing-video"' in response.text

def test_media_management_page_uses_database_rows(client):
    """Media management page should render DB-backed library rows and stats."""
    with TestingSessionLocal() as db:
        db.add_all(
            [
                MediaItem(
                    youtube_id="realabc12345",
                    title="Real Song One",
                    artist="Artist One",
                    media_path="/media/real-song-one.mp4",
                    vocals_path="/media/real-song-one.vocals.wav",
                    lyrics_path="/media/real-song-one.lrc",
                    missing=False,
                ),
                MediaItem(
                    youtube_id="realdef67890",
                    title="Real Song Two",
                    artist="Artist Two",
                    media_path="/media/real-song-two.mp4",
                    missing=False,
                ),
                MediaItem(
                    title="Real Song Missing",
                    artist="Artist Missing",
                    media_path="/media/real-song-missing.mp4",
                    lyrics_path="/media/real-song-missing.lrc",
                    missing=True,
                ),
                MediaItem(
                    title="WhisperX Song",
                    artist="Artist JSON",
                    media_path="/media/whisperx-song.mp4",
                    lyrics_path="/media/whisperx-song.json",
                    missing=False,
                ),
                MediaItem(
                    title="CDG Song",
                    artist="Artist CDG",
                    media_path="/media/cdg-song.mp4",
                    lyrics_path="/media/cdg-song.cdg",
                    missing=False,
                ),
            ]
        )
        db.commit()

    response = client.get("/media")
    assert response.status_code == 200
    content = response.content

    assert b"Real Song One" in content
    assert b"Artist One" in content
    assert b"Real Song Missing" in content
    assert b"https://i.ytimg.com/vi/realabc12345/hqdefault.jpg" in content
    assert b'data-media-path="/media/real-song-one.mp4"' in content
    assert b'data-lyrics-path="/media/real-song-one.lrc"' in content
    assert b'data-lyrics-path="/media/whisperx-song.json"' in content
    assert b'data-lyrics-path="/media/cdg-song.cdg"' in content

    assert b'data-action="add-to-queue"' in content
    assert b'data-action="edit"' not in content
    assert b'data-action="delete"' not in content
    assert b'data-action="rename"' not in content
    assert b'id="media-edit-modal"' not in content
    assert b"Missing" in content
    assert b'data-has-multi-track="true"' in content
    assert b'data-has-lyrics="true"' in content
    assert b'data-has-multi-track="false"' in content
    assert b'data-has-lyrics="false"' in content
    assert b'data-lyrics-kind="json"' in content
    assert b'data-lyrics-kind="cdg"' in content
    assert b"CDG" in content
    assert b"lyrics" in content
    assert b"synced" in content

def test_media_management_page_hides_edit_controls_for_guest(client):
    """Guest media library should be queue-only."""
    with TestingSessionLocal() as db:
        db.add(
            MediaItem(
                title="Admin Delete Song",
                artist="Artist",
                media_path="/media/admin-delete-song.mp4",
                missing=False,
            )
        )
        db.commit()

    response = client.get("/media")

    assert response.status_code == 200
    assert b'data-action="add-to-queue"' in response.content
    assert b'data-action="edit"' not in response.content
    assert b'data-action="delete"' not in response.content
    assert b'data-action="scan-library"' not in response.content
    assert b'data-action="upload-media"' not in response.content


def test_media_management_page_shows_guest_task_controls_for_own_failed_task(client):
    """Guests should see retry/delete controls for their own failed queue task."""
    client.cookies.set("karaoke_guest_id", "guest-owner")
    with TestingSessionLocal() as db:
        media = MediaItem(
            youtube_id="guest-task-media",
            title="Guest Task Media",
            media_path="/media/guest-task-media.mp4",
            missing=True,
        )
        db.add(media)
        db.commit()
        db.refresh(media)

        queue_item = QueueItem(
            media_id=media.id,
            position=1,
            requested_karaoke=False,
            user_id="guest-owner",
            status=QueueStatus.FAILED.value,
        )
        db.add(queue_item)
        db.commit()
        db.refresh(queue_item)

        task = ProcessingTask(
            task_type="queue_prepare",
            source_kind="youtube",
            target_queue_item_id=queue_item.id,
            target_media_item_id=media.id,
            status=ProcessingTaskStatus.FAILED.value,
            stage="failed",
            last_error_summary="old error",
        )
        db.add(task)
        db.commit()

    response = client.get("/media")

    assert response.status_code == 200
    assert b'id="media-task-panel"' in response.content
    assert b'data-action="retry-task"' in response.content
    assert b'data-action="delete-task"' in response.content
    assert b'data-action="cancel-task"' not in response.content

def test_media_management_page_shows_edit_controls_for_admin(client):
    """Admin media library should include edit and delete actions."""
    authenticate_admin_client(client)
    with TestingSessionLocal() as db:
        db.add(
            MediaItem(
                title="Admin Delete Song",
                artist="Artist",
                media_path="/media/admin-delete-song.mp4",
                missing=False,
            )
        )
        db.commit()

    response = client.get("/media")

    assert response.status_code == 200
    assert b'data-action="edit"' in response.content
    assert b'data-action="delete"' in response.content
    assert b'data-action="scan-library"' in response.content
    assert b'data-action="upload-media"' in response.content
    assert b'data-action="open-trim-editor"' in response.content
    assert b'id="media-edit-lyrics-whisperx-language-code"' in response.content
    assert b'data-action="download-media-package"' in response.content
    assert b"File Management" in response.content
    assert b'id="media-file-management-panel"' in response.content
    assert b'id="media-edit-files-list"' in response.content
    assert b'id="media-download-package-button"' in response.content

def test_media_scan_route_reconciles_filesystem_and_database(client, tmp_path):
    """Manual media scan route should create and mark rows from filesystem diff."""
    authenticate_admin_client(client)
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        (settings.media_path / "scan-song.mp4").write_text("video", encoding="utf-8")

        with TestingSessionLocal() as db:
            db.add(
                MediaItem(
                    title="To Missing",
                    media_path="/media/should-be-missing.mp4",
                    missing=False,
                )
            )
            db.commit()

        response = client.post("/api/media/scan")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "ok"
        assert payload["summary"]["created"] == 1
        assert payload["summary"]["marked_missing"] == 1

        with TestingSessionLocal() as db:
            created = db.query(MediaItem).filter(MediaItem.media_path == "/media/scan-song.mp4").first()
            assert created is not None
            assert created.title == "scan-song"

            missing_row = db.query(MediaItem).filter(MediaItem.media_path == "/media/should-be-missing.mp4").first()
        assert missing_row is not None
        assert missing_row.missing is True
    finally:
        settings.media_path = original_media

def test_media_scan_route_requires_admin(client):
    """Guest users should not be able to trigger library scans."""
    response = client.post("/api/media/scan")

    assert response.status_code == 403
    assert response.json()["detail"] == "Admin session required"

def test_media_scan_single_item_route_refreshes_sidecars(client, tmp_path, monkeypatch):
    """Single-item media scan route should refresh vocals and lyrics sidecars."""
    authenticate_admin_client(client)
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)

        media_file = settings.media_path / "route-single-item.mp4"
        vocals_file = settings.media_path / "route-single-item.vocals.mp3"
        lyrics_file = settings.media_path / "route-single-item.lrc"
        media_file.write_text("video", encoding="utf-8")
        vocals_file.write_text("vocals", encoding="utf-8")
        lyrics_file.write_text("[00:01.00]lyrics", encoding="utf-8")

        with TestingSessionLocal() as db:
            media = MediaItem(
                title="Route Single Item",
                media_path="/media/route-single-item.mp4",
                missing=True,
            )
            db.add(media)
            db.commit()
            media_id = media.id

        monkeypatch.setattr(
            "routes.media_library.media_library_sync_service.thumbnail_service.ensure_thumbnail_for_media_file",
            lambda path: False,
        )

        response = client.post(f"/api/media/{media_id}/scan")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "ok"
        assert payload["summary"]["scanned_files"] == 1
        assert payload["summary"]["restored"] == 1
        assert payload["summary"]["sidecars_updated"] == 1

        with TestingSessionLocal() as db:
            stored = db.query(MediaItem).filter(MediaItem.id == media_id).first()
            assert stored is not None
            assert stored.missing is False
            assert stored.vocals_path == "/media/route-single-item.vocals.mp3"
            assert stored.lyrics_path == "/media/route-single-item.lrc"
            assert stored.last_scanned_at is not None
    finally:
        settings.media_path = original_media

def test_media_delete_route_removes_row_files_and_queue_items(client, tmp_path):
    """Delete route should remove media rows, queue rows, and local files."""
    authenticate_admin_client(client)
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        (settings.cache_path / "lyrics").mkdir(parents=True, exist_ok=True)

        media_file = settings.media_path / "delete-route.mp4"
        vocals_file = settings.media_path / "delete-route.vocals.mp3"
        lyrics_file = settings.cache_path / "lyrics" / "delete-route.lrc"
        media_file.write_text("video", encoding="utf-8")
        vocals_file.write_text("vocals", encoding="utf-8")
        lyrics_file.write_text("[00:01.00]lyrics", encoding="utf-8")

        with TestingSessionLocal() as db:
            media = MediaItem(
                title="Delete Route",
                artist="Artist",
                media_path="/media/delete-route.mp4",
                vocals_path="/media/delete-route.vocals.mp3",
                lyrics_path="/cache/lyrics/delete-route.lrc",
                missing=False,
            )
            db.add(media)
            db.flush()
            db.add(
                QueueItem(
                    media_id=media.id,
                    position=1000,
                    status=QueueStatus.PENDING,
                )
            )
            db.commit()
            media_id = media.id

        response = client.delete(f"/api/media/{media_id}")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "ok"
        assert payload["summary"]["deleted_files"] == 3
        assert payload["summary"]["removed_queue_items"] == 1

        assert not media_file.exists()
        assert not vocals_file.exists()
        assert not lyrics_file.exists()

        with TestingSessionLocal() as db:
            assert db.query(MediaItem).filter(MediaItem.id == media_id).first() is None
            assert db.query(QueueItem).filter(QueueItem.media_id == media_id).count() == 0
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache

def test_media_delete_route_rejects_playing_item(client):
    """Delete route should reject items that are currently playing."""
    authenticate_admin_client(client)
    with TestingSessionLocal() as db:
        media = MediaItem(
            title="Playing Route",
            artist="Artist",
            media_path="/media/playing-route.mp4",
            missing=False,
        )
        db.add(media)
        db.flush()
        db.add(
            QueueItem(
                media_id=media.id,
                position=1000,
                status=QueueStatus.PLAYING,
            )
        )
        db.commit()
        media_id = media.id

    response = client.delete(f"/api/media/{media_id}")
    assert response.status_code == 409
    assert "currently playing" in response.json()["detail"].lower()

def test_media_delete_route_requires_admin(client):
    """Guest users should not be able to delete media through the API."""
    with TestingSessionLocal() as db:
        media = MediaItem(
            title="Guest Delete Blocked",
            media_path="/media/guest-delete-blocked.mp4",
            missing=False,
        )
        db.add(media)
        db.commit()
        media_id = media.id

    response = client.delete(f"/api/media/{media_id}")

    assert response.status_code == 403
    assert response.json()["detail"] == "Admin session required"


def test_media_file_manifest_route_returns_files_and_requires_admin(client, tmp_path):
    """File manifest routes should be admin-only and expose the tracked files."""
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        (settings.cache_path / "lyrics").mkdir(parents=True, exist_ok=True)

        media_file = settings.media_path / "manifest-route.mp4"
        vocals_file = settings.media_path / "manifest-route.vocals.wav"
        lyrics_file = settings.cache_path / "lyrics" / "manifest-route.lrc"
        media_file.write_bytes(b"video")
        vocals_file.write_bytes(b"vocals")

        with TestingSessionLocal() as db:
            media = MediaItem(
                title="Manifest Route",
                artist="Artist",
                media_path="/media/manifest-route.mp4",
                vocals_path="/media/manifest-route.vocals.wav",
                lyrics_path="/cache/lyrics/manifest-route.lrc",
                missing=False,
            )
            db.add(media)
            db.commit()
            media_id = media.id

        guest_response = client.get(f"/api/media/{media_id}/files")
        assert guest_response.status_code == 403

        authenticate_admin_client(client)
        response = client.get(f"/api/media/{media_id}/files")
        assert response.status_code == 200
        payload = response.json()
        assert payload["download_name"] == "manifest-route.zip"
        assert payload["has_multi_track"] is True
        assert payload["has_lyrics"] is False
        assert [entry["kind"] for entry in payload["files"]] == ["main", "vocals"]
        assert payload["files"][0]["exists"] is True
        assert payload["files"][1]["downloadable"] is True
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache


def test_media_file_download_route_returns_attachment(client, tmp_path):
    """Individual media files should download as attachments."""
    authenticate_admin_client(client)
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)

        media_file = settings.media_path / "download-route.mp4"
        media_file.write_bytes(b"video-bytes")

        with TestingSessionLocal() as db:
            media = MediaItem(
                title="Download Route",
                media_path="/media/download-route.mp4",
                missing=False,
            )
            db.add(media)
            db.commit()
            media_id = media.id

        response = client.get(f"/api/media/{media_id}/files/main/download")
        assert response.status_code == 200
        assert response.headers["content-disposition"].startswith('attachment; filename="download-route.mp4"')
        assert response.content == b"video-bytes"
    finally:
        settings.media_path = original_media


def test_media_file_delete_route_clears_sidecar_and_rejects_main(client, tmp_path):
    """Sidecar deletion should work while main-file deletion stays blocked."""
    authenticate_admin_client(client)
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)

        vocals_file = settings.media_path / "delete-route.vocals.wav"
        vocals_file.write_bytes(b"vocals")

        with TestingSessionLocal() as db:
            media = MediaItem(
                title="Delete Route",
                media_path="/media/delete-route.mp4",
                vocals_path="/media/delete-route.vocals.wav",
                missing=False,
            )
            db.add(media)
            db.commit()
            media_id = media.id

        response = client.delete(f"/api/media/{media_id}/files/vocals")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "ok"
        assert payload["summary"]["kind"] == "vocals"
        assert not vocals_file.exists()

        with TestingSessionLocal() as db:
            stored = db.query(MediaItem).filter(MediaItem.id == media_id).first()
            assert stored is not None
            assert stored.vocals_path is None

        main_response = client.delete(f"/api/media/{media_id}/files/main")
        assert main_response.status_code == 400
        assert "cannot be deleted" in main_response.json()["detail"].lower()
    finally:
        settings.media_path = original_media


def test_media_package_download_route_returns_zip(client, tmp_path):
    """The ZIP download should include all available files using stored entries."""
    authenticate_admin_client(client)
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        (settings.cache_path / "lyrics").mkdir(parents=True, exist_ok=True)

        media_file = settings.media_path / "package-route.mp4"
        vocals_file = settings.media_path / "package-route.vocals.wav"
        lyrics_file = settings.cache_path / "lyrics" / "package-route.json"
        thumb_file = MediaThumbnailService.thumbnail_path_for_media_file(media_file)
        media_file.write_bytes(b"video-bytes")
        vocals_file.write_bytes(b"vocals-bytes")
        lyrics_file.write_text("{}", encoding="utf-8")
        thumb_file.parent.mkdir(parents=True, exist_ok=True)
        thumb_file.write_bytes(b"thumb-bytes")

        with TestingSessionLocal() as db:
            media = MediaItem(
                title="Package Route",
                artist="Artist",
                media_path="/media/package-route.mp4",
                vocals_path="/media/package-route.vocals.wav",
                lyrics_path="/cache/lyrics/package-route.json",
                missing=False,
            )
            db.add(media)
            db.commit()
            media_id = media.id

        response = client.get(f"/api/media/{media_id}/download")
        assert response.status_code == 200
        assert response.headers["content-disposition"].startswith('attachment; filename="package-route.zip"')
        with zipfile.ZipFile(BytesIO(response.content)) as archive:
            assert archive.namelist() == [
                "package-route.mp4",
                "package-route.vocals.wav",
                "package-route.json",
                "package-route.jpg",
            ]
            assert archive.getinfo("package-route.mp4").compress_type == zipfile.ZIP_STORED
            assert archive.read("package-route.mp4") == b"video-bytes"
            assert archive.read("package-route.vocals.wav") == b"vocals-bytes"
            assert archive.read("package-route.json") == b"{}"
            assert archive.read("package-route.jpg") == b"thumb-bytes"
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache

def test_media_rename_route_updates_database_and_files(client, tmp_path):
    """Rename route should update metadata and on-disk assets."""
    authenticate_admin_client(client)
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        (settings.cache_path / "lyrics").mkdir(parents=True, exist_ok=True)

        old_media = settings.media_path / "old-route.mp4"
        old_vocals = settings.media_path / "old-route.vocals.wav"
        old_lyrics = settings.cache_path / "lyrics" / "old-route.lrc"
        old_media.write_text("video", encoding="utf-8")
        old_vocals.write_text("vocals", encoding="utf-8")
        old_lyrics.write_text("[00:01.00]lyrics", encoding="utf-8")

        with TestingSessionLocal() as db:
            media = MediaItem(
                title="Old Route",
                artist="Old Artist",
                media_path="/media/old-route.mp4",
                vocals_path="/media/old-route.vocals.wav",
                lyrics_path="/cache/lyrics/old-route.lrc",
                missing=False,
            )
            db.add(media)
            db.commit()
            media_id = media.id

        response = client.patch(
            f"/api/media/{media_id}",
            json={
                "title": "New Route",
                "artist": "New Artist",
                "rename_on_disk": True,
            },
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "ok"
        assert payload["summary"]["renamed_files"] == 3

        expected_stem = build_media_stem("New Route", "New Artist", fallback="old-route")
        assert not old_media.exists()
        assert not old_vocals.exists()
        assert not old_lyrics.exists()
        assert (settings.media_path / f"{expected_stem}.mp4").exists()
        assert (settings.media_path / f"{expected_stem}.vocals.wav").exists()
        assert (settings.cache_path / "lyrics" / f"{expected_stem}.lrc").exists()

        with TestingSessionLocal() as db:
            stored = db.query(MediaItem).filter(MediaItem.id == media_id).first()
            assert stored is not None
            assert stored.title == "New Route"
            assert stored.artist == "New Artist"
            assert stored.media_path == f"/media/{expected_stem}.mp4"
            assert stored.vocals_path == f"/media/{expected_stem}.vocals.wav"
            assert stored.lyrics_path == f"/cache/lyrics/{expected_stem}.lrc"
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache

def test_media_rename_route_can_start_karaoke_task(client, tmp_path):
    """Saving media edits with AI karaoke should start a media task."""
    authenticate_admin_client(client)
    original_media = settings.media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        media_file = settings.media_path / "edit-karaoke.mp4"
        media_file.write_bytes(b"video")
        with TestingSessionLocal() as db:
            media = MediaItem(
                title="Edit Karaoke",
                artist="Artist",
                file_stem="edit-karaoke",
                media_path="/media/edit-karaoke.mp4",
                missing=False,
            )
            db.add(media)
            db.commit()
            media_id = media.id

        healthy = DemucsHealthResponse(api_url="http://demucs", healthy=True, detail="ok")
        with (
            patch(
                "routes.media_library.runtime_settings_service.get_demucs_health",
                return_value=healthy,
            ),
            patch("routes.media_library.task_execution_coordinator.start") as mock_start,
        ):
            response = client.patch(
                f"/api/media/{media_id}",
                json={
                    "title": "Edit Karaoke",
                    "artist": "Artist",
                    "rename_on_disk": False,
                    "is_karaoke": True,
                },
            )

        assert response.status_code == 200
        payload = response.json()
        assert payload["karaoke_requested"] is True
        assert payload["karaoke_started"] is True
        assert isinstance(payload["karaoke_task_id"], int)
        mock_start.assert_called_once_with(payload["karaoke_task_id"])
    finally:
        settings.media_path = original_media

def test_media_rename_route_requires_admin(client):
    """Guest users should not be able to edit media metadata."""
    with TestingSessionLocal() as db:
        media = MediaItem(
            title="Guest Edit Blocked",
            media_path="/media/guest-edit-blocked.mp4",
            missing=False,
        )
        db.add(media)
        db.commit()
        media_id = media.id

    response = client.patch(
        f"/api/media/{media_id}",
        json={
            "title": "Blocked",
            "artist": None,
            "rename_on_disk": False,
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Admin session required"

def test_media_rename_route_persists_lyrics_text(client, tmp_path):
    """Media edit should preserve the existing lyrics suffix when saving edits."""
    authenticate_admin_client(client)
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        settings.cache_path.mkdir(parents=True, exist_ok=True)
        media_file = settings.media_path / "editable.mp4"
        media_file.write_text("video", encoding="utf-8")
        existing_lyrics = settings.media_path / "editable.lrc"
        existing_lyrics.write_text("[00:01.00]Existing line", encoding="utf-8")

        with TestingSessionLocal() as db:
            media = MediaItem(
                title="Editable",
                artist="Singer",
                file_stem="editable",
                media_path="/media/editable.mp4",
                lyrics_path="/media/editable.lrc",
                missing=False,
            )
            db.add(media)
            db.commit()
            media_id = media.id

        response = client.patch(
            f"/api/media/{media_id}",
            json={
                "title": "Editable",
                "artist": "Singer",
                "rename_on_disk": False,
                "lyrics_text": "Plain edited lyrics",
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["summary"]["lyrics_path"] == "/media/editable.lrc"
        assert (settings.media_path / "editable.lrc").read_text(
            encoding="utf-8"
        ) == "Plain edited lyrics"

        with TestingSessionLocal() as db:
            stored = db.query(MediaItem).filter(MediaItem.id == media_id).first()
            assert stored is not None
            assert stored.lyrics_path == "/media/editable.lrc"
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache

def test_media_scan_preserves_edited_media_adjacent_lyrics(client, tmp_path):
    """Library scan should keep lyrics saved from the edit modal."""
    authenticate_admin_client(client)
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        settings.cache_path.mkdir(parents=True, exist_ok=True)
        media_file = settings.media_path / "scan-edit.mp4"
        media_file.write_text("video", encoding="utf-8")

        with TestingSessionLocal() as db:
            media = MediaItem(
                title="Scan Edit",
                artist="Singer",
                file_stem="scan-edit",
                media_path="/media/scan-edit.mp4",
                missing=False,
            )
            db.add(media)
            db.commit()
            media_id = media.id

        response = client.patch(
            f"/api/media/{media_id}",
            json={
                "title": "Scan Edit",
                "artist": "Singer",
                "rename_on_disk": False,
                "lyrics_text": "[00:01.00]Still here",
                "lyrics_format": "lrc",
            },
        )
        assert response.status_code == 200
        assert response.json()["summary"]["lyrics_path"] == "/media/scan-edit.lrc"

        scan_response = client.post("/api/media/scan")
        assert scan_response.status_code == 200

        with TestingSessionLocal() as db:
            stored = db.query(MediaItem).filter(MediaItem.id == media_id).first()
            assert stored is not None
            assert stored.lyrics_path == "/media/scan-edit.lrc"
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache

def test_media_edit_patch_persists_json_lyrics_sidecar(client, tmp_path):
    """Media edit should accept WhisperX JSON lyrics sidecars."""
    authenticate_admin_client(client)
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        settings.cache_path.mkdir(parents=True, exist_ok=True)
        media_file = settings.media_path / "editable-json.mp4"
        media_file.write_text("video", encoding="utf-8")

        with TestingSessionLocal() as db:
            media = MediaItem(
                title="Editable JSON",
                artist="Singer",
                file_stem="editable-json",
                media_path="/media/editable-json.mp4",
                missing=False,
            )
            db.add(media)
            db.commit()
            media_id = media.id

        response = client.patch(
            f"/api/media/{media_id}",
            json={
                "title": "Editable JSON",
                "artist": "Singer",
                "rename_on_disk": False,
                "lyrics_text": '[{"time":2.0,"text":"Line"}]',
                "lyrics_format": "json",
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["summary"]["lyrics_path"] == "/media/editable-json.json"
        assert (settings.media_path / "editable-json.json").read_text(
            encoding="utf-8"
        ) == '[{"time":2.0,"text":"Line"}]'

        with TestingSessionLocal() as db:
            stored = db.query(MediaItem).filter(MediaItem.id == media_id).first()
            assert stored is not None
            assert stored.lyrics_path == "/media/editable-json.json"
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache


def test_media_edit_patch_converts_ttml_and_skips_alignment(client, tmp_path):
    """Media edit should convert TTML into JSON and skip WhisperX alignment."""
    authenticate_admin_client(client)
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        settings.cache_path.mkdir(parents=True, exist_ok=True)
        media_file = settings.media_path / "editable-ttml.mp4"
        media_file.write_text("video", encoding="utf-8")

        with TestingSessionLocal() as db:
            media = MediaItem(
                title="Editable TTML",
                artist="Singer",
                file_stem="editable-ttml",
                media_path="/media/editable-ttml.mp4",
                missing=False,
            )
            db.add(media)
            db.commit()
            media_id = media.id

        healthy = DemucsHealthResponse(api_url="http://demucs", healthy=True, detail="ok")
        with (
            patch("routes.media_library.runtime_settings_service.get_demucs_health", return_value=healthy),
            patch("routes.media_library.task_execution_coordinator.start") as mock_start,
        ):
            response = client.patch(
                f"/api/media/{media_id}",
                json={
                    "title": "Editable TTML",
                    "artist": "Singer",
                    "rename_on_disk": False,
                    "is_karaoke": True,
                    "align_lyrics": True,
                    "process_lyrics_lines": True,
                    "max_line_length": 42,
                    "max_line_length_cjk": 15,
                    "lyrics_text": TTML_SAMPLE,
                    "lyrics_format": "ttml",
                    "whisperx_align_language_override": "KO",
                },
            )

        assert response.status_code == 200
        payload = response.json()
        assert payload["karaoke_started"] is True
        assert payload["summary"]["lyrics_path"] == "/media/editable-ttml.json"
        mock_start.assert_called()
        saved_payload = json.loads((settings.media_path / "editable-ttml.json").read_text(encoding="utf-8"))
        assert saved_payload["segments"][0]["text"] == "I know that the bar closes at 11"

        with TestingSessionLocal() as db:
            task = db.query(ProcessingTask).filter(
                ProcessingTask.id == payload["karaoke_task_id"]
            ).one()
            assert task.task_type == "media_karaoke"
            assert task.whisperx_align_language_override is None
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache

def test_media_edit_patch_rewraps_ttml_lines_when_requested(client, tmp_path, monkeypatch):
    """Media edit applies the rewrap setting to word-timed TTML without WhisperX."""
    authenticate_admin_client(client)
    monkeypatch.setattr(settings, "media_path", tmp_path / "media")
    monkeypatch.setattr(settings, "cache_path", tmp_path / "cache")
    settings.media_path.mkdir(parents=True, exist_ok=True)
    settings.cache_path.mkdir(parents=True, exist_ok=True)
    (settings.media_path / "rewrap-edit.mp4").write_text("video", encoding="utf-8")

    with TestingSessionLocal() as db:
        media = MediaItem(
            title="Rewrap Edit",
            artist="Singer",
            file_stem="rewrap-edit",
            media_path="/media/rewrap-edit.mp4",
            missing=False,
        )
        db.add(media)
        db.commit()
        media_id = media.id

    response = client.patch(
        f"/api/media/{media_id}",
        json={
            "title": "Rewrap Edit",
            "artist": "Singer",
            "rename_on_disk": False,
            "is_karaoke": False,
            "process_lyrics_lines": True,
            "max_line_length": 16,
            "max_line_length_cjk": 12,
            "lyrics_text": TTML_SAMPLE,
            "lyrics_format": "ttml",
        },
    )

    assert response.status_code == 200
    segments = json.loads((settings.media_path / "rewrap-edit.json").read_text(encoding="utf-8"))["segments"]
    assert len(segments) > 1
    assert all(len(segment["text"]) <= 16 for segment in segments)


def test_media_edit_alignment_with_existing_vocals_creates_align_task(client, tmp_path):
    """Media edit should align lyrics only when guide vocals already exist."""
    authenticate_admin_client(client)
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        settings.cache_path.mkdir(parents=True, exist_ok=True)
        (settings.media_path / "align-existing.mp4").write_text("video", encoding="utf-8")
        (settings.media_path / "align-existing.vocals.wav").write_text("vocals", encoding="utf-8")

        with TestingSessionLocal() as db:
            media = MediaItem(
                title="Align Existing",
                artist="Singer",
                file_stem="align-existing",
                media_path="/media/align-existing.mp4",
                vocals_path="/media/align-existing.vocals.wav",
                missing=False,
            )
            db.add(media)
            db.commit()
            media_id = media.id

        healthy = DemucsHealthResponse(api_url="http://demucs", healthy=True, detail="ok")
        with patch(
            "routes.media_library.runtime_settings_service.get_demucs_health",
            return_value=healthy,
        ):
            response = client.patch(
                f"/api/media/{media_id}",
                json={
                    "title": "Align Existing",
                    "artist": "Singer",
                    "rename_on_disk": False,
                    "align_lyrics": True,
                    "process_lyrics_lines": True,
                    "max_line_length": 42,
                    "max_line_length_cjk": 15,
                    "lyrics_text": "[00:01.00]Line",
                    "lyrics_format": "lrc",
                    "whisperx_align_language_override": "KO",
                },
            )

        assert response.status_code == 200
        payload = response.json()
        assert payload["karaoke_started"] is True
        assert isinstance(payload["karaoke_task_id"], int)
        assert payload["summary"]["lyrics_path"] == "/media/align-existing.lrc"

        with TestingSessionLocal() as db:
            task = db.query(ProcessingTask).filter(
                ProcessingTask.id == payload["karaoke_task_id"]
            ).one()
            assert task.task_type == "media_lyrics_align"
            assert task.target_media_item_id == media_id
            assert task.whisperx_align_language_override == "ko"
            assert task.process_lyrics_lines is True
            assert task.max_line_length == 42
            assert task.max_line_length_cjk == 15
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache

def test_media_edit_alignment_without_vocals_creates_karaoke_align_task(client, tmp_path):
    """Media edit alignment without vocals should run separation plus alignment."""
    authenticate_admin_client(client)
    original_media = settings.media_path
    original_cache = settings.cache_path
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        settings.cache_path.mkdir(parents=True, exist_ok=True)
        (settings.media_path / "align-new.mp4").write_text("video", encoding="utf-8")

        with TestingSessionLocal() as db:
            media = MediaItem(
                title="Align New",
                artist="Singer",
                file_stem="align-new",
                media_path="/media/align-new.mp4",
                missing=False,
            )
            db.add(media)
            db.commit()
            media_id = media.id

        healthy = DemucsHealthResponse(api_url="http://demucs", healthy=True, detail="ok")
        with patch(
            "routes.media_library.runtime_settings_service.get_demucs_health",
            return_value=healthy,
        ):
            response = client.patch(
                f"/api/media/{media_id}",
                json={
                    "title": "Align New",
                    "artist": "Singer",
                    "rename_on_disk": False,
                    "align_lyrics": True,
                    "process_lyrics_lines": True,
                    "max_line_length": 48,
                    "max_line_length_cjk": 18,
                    "lyrics_text": "Plain line",
                    "lyrics_format": "txt",
                    "whisperx_align_language_override": "FR",
                },
            )

        assert response.status_code == 200
        payload = response.json()
        assert payload["karaoke_started"] is True

        with TestingSessionLocal() as db:
            task = db.query(ProcessingTask).filter(
                ProcessingTask.id == payload["karaoke_task_id"]
            ).one()
            assert task.task_type == "media_karaoke_align"
            assert task.target_media_item_id == media_id
            assert task.whisperx_align_language_override == "fr"
            assert task.process_lyrics_lines is True
            assert task.max_line_length == 48
            assert task.max_line_length_cjk == 18
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache


def test_mp3_tag_preview_and_upload(client, tmp_path, monkeypatch, tagged_mp3):
    monkeypatch.setattr(settings, "media_path", tmp_path)
    files = {"file": ("track.mp3", tagged_mp3, "audio/mpeg")}
    preview = client.post("/api/media/id3", files=files)
    assert preview.json() == {"title": "夜 Song", "artist": "Singer"}
    assert not list(tmp_path.iterdir())

    for fields, expected in [
        ({}, "Singer - 夜 Song.mp3"),
        ({"artist": "Custom"}, "Custom - 夜 Song.mp3"),
        ({"title": "Edited"}, "Singer - Edited.mp3"),
    ]:
        response = client.post("/api/media/upload", files=files, data={"add_to_queue": "false", **fields})
        assert response.status_code == 200
        assert response.json()["filename"] == expected
        assert (tmp_path / expected).read_bytes() == tagged_mp3


def test_invalid_mp3_preview(client):
    response = client.post("/api/media/id3", files={"file": ("bad.mp3", b"ID3")})
    assert response.json() == {"title": None, "artist": None}


def test_zip_uses_main_mp3_tags(client, tmp_path, monkeypatch, tagged_mp3):
    monkeypatch.setattr(settings, "media_path", tmp_path)
    bundle = BytesIO()
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("track.mp3", tagged_mp3)
    response = client.post("/api/media/upload", data={"add_to_queue": "false"},
                           files={"file": ("bundle.zip", bundle.getvalue())})
    assert response.status_code == 200
    with TestingSessionLocal() as db:
        item = db.get(MediaItem, response.json()["media_id"])
        assert (item.title, item.artist, item.file_stem) == ("夜 Song", "Singer", "track")
