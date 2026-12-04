from .common import *
import threading
from html.parser import HTMLParser
from routes.pages import auth_service, build_docs_url
from uvicorn import Config


def test_settings_page_renders_separation_backend_controls(client):
    authenticate_admin_client(client)
    response = client.get("/settings")

    assert response.status_code == 200
    assert 'id="separation_backend"' in response.text
    assert 'id="sherpa_spleeter_model"' in response.text
    assert 'value="sherpa_spleeter"' in response.text



def test_get_empty_queue(client):
    """Test getting empty queue."""
    response = client.get("/api/queue/")
    assert response.status_code == 200
    assert response.json() == []

def test_get_queue_with_items(client):
    """Test getting queue with items."""
    # Add items
    client.post(
        "/api/queue/",
        json={
            "youtube_id": "test1",
            "title": "Song 1",
            "is_karaoke": False,
        },
    )
    client.post(
        "/api/queue/",
        json={
            "youtube_id": "test2",
            "title": "Song 2",
            "is_karaoke": True,
        },
    )

    # Get queue
    response = client.get("/api/queue/")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    assert data[0]["title"] == "Song 1"
    assert data[1]["title"] == "Song 2"


def test_get_queue_exposes_retry_for_owned_failed_task(client):
    """A failed queue task should expose its retry action to its owner."""
    with TestingSessionLocal() as db:
        media = MediaItem(
            youtube_id="queue-retry-action",
            file_stem="queue-retry-action",
            title="Queue Retry Action",
            media_path="/media/queue-retry-action.mp4",
            missing=False,
        )
        db.add(media)
        db.commit()
        db.refresh(media)
        queue_item = QueueItem(
            media_id=media.id,
            position=1,
            user_id="queue-owner",
            status=QueueStatus.FAILED.value,
        )
        db.add(queue_item)
        db.commit()
        db.refresh(queue_item)
        db.add(
            ProcessingTask(
                task_type="queue_prepare",
                source_kind="youtube",
                target_queue_item_id=queue_item.id,
                target_media_item_id=media.id,
                status=ProcessingTaskStatus.FAILED.value,
                stage="failed",
            )
        )
        db.commit()
        queue_item_id = queue_item.id

    client.cookies.set("karaoke_guest_id", "queue-owner")
    response = client.get("/api/queue/")

    assert response.status_code == 200
    payload = next(item for item in response.json() if item["id"] == queue_item_id)
    assert payload["can_retry_task"] is True
    assert payload["task_id"] is not None

def test_get_current_item_empty(client):
    """Test getting current item when queue is empty."""
    response = client.get("/api/queue/current")
    assert response.status_code == 200
    assert response.json() is None

def test_get_current_item_includes_cdg_lyrics_path(client):
    """Current item responses should preserve CDG lyrics sidecars."""
    created = client.post(
        "/api/queue/",
        json={"youtube_id": "cdg-current-1", "title": "CDG Current", "is_karaoke": False},
    ).json()

    db = TestingSessionLocal()
    try:
        row = db.query(QueueItem).filter(QueueItem.id == created["id"]).first()
        assert row is not None
        assert row.media is not None
        row.status = QueueStatus.PLAYING
        row.media.lyrics_path = "/media/cdg-current.cdg"
        db.commit()
    finally:
        db.close()

    response = client.get("/api/queue/current")
    assert response.status_code == 200
    payload = response.json()
    assert payload is not None
    assert payload["lyrics_path"] == "/media/cdg-current.cdg"

def test_get_next_item_empty(client):
    """Test getting next item when queue is empty."""
    response = client.get("/api/queue/next")
    assert response.status_code == 200
    assert response.json() is None

def test_queue_page_loads(client):
    """Test queue page renders."""
    response = client.get("/queue")
    assert response.status_code == 200
    assert b"Karaoke Queue" in response.content
    assert b'id="queue-singer-name"' in response.content
    assert b'id="singer-name-modal"' in response.content
    assert 'href="/help/tasks/for-users/"' in response.text
    assert "New to Karaoke? Read the user guide." in response.text
    assert 'href="/help/tasks/for-users/#queue-a-song"' in response.text
    assert 'href="/help/tasks/karaoke-tasks/#control-queue-remotely"' in response.text
    assert 'href="/help/tasks/stage-and-branding/#modify-lyrics-from-queue-control"' in response.text
    assert b"queue-config-modal" in response.content
    assert b"Configure Queue" in response.content
    assert b"queue-toast" in response.content
    assert b"queue-config-lyrics-detail" in response.content
    assert 'aria-label="Open queue lyrics help"' in response.text
    assert 'href="/help/tasks/create-ai-karaoke/#create-karaoke-from-a-music-video"' in response.text
    assert 'href="/help/tasks/create-ai-karaoke/#ttml-lyrics-upgrade"' in response.text
    assert 'id="queue-config-rewrap-options"' in response.text
    assert 'id="queue-config-language-options"' in response.text
    assert 'class="grid grid-cols-3 gap-2"' in response.text
    assert b"flex-none shrink-0" in response.content
    assert 'id="stage-remote-vocals-toggle-btn"' in response.text
    assert 'id="stage-remote-vocals-volume-slider"' in response.text
    assert 'id="stage-remote-vocals-volume-label"' in response.text
    assert 'id="stage-remote-lyrics-settings-btn"' in response.text
    assert 'id="stage-remote-lyrics-settings-panel"' in response.text
    assert 'id="stage-remote-stage-select"' in response.text
    assert 'id="stage-remote-lyrics-preset-select"' in response.text
    assert 'id="stage-remote-seek-forward-btn"' in response.text
    assert 'id="qr-toggle-btn"' not in response.text
    assert 'id="queue-library-shortcuts"' in response.text
    assert 'href="/media"' in response.text
    assert 'href="/upload"' in response.text
    assert 'href="/queue/lyrics"' in response.text
    assert 'accept=".lrc,.txt,.json,.ttml"' in response.text
    assert response.text.index('id="search-input"') < response.text.index('id="stage-remote-play-pause-btn"')
    assert 'id="queue-as-settings-panel"' not in response.text
    assert 'id="queue-config-queue-as-panel"' not in response.text
    assert 'id="clear-all-btn"' not in response.text
    assert "queue-move-up-" not in response.text
    assert "skipToSong(" not in response.text
    assert 'aria-label="Settings"' not in response.text
    assert 'aria-label="Stage"' not in response.text
    assert 'aria-label="Upload"' not in response.text
    assert "shield_person" not in response.text

def test_queue_lyrics_page_loads(client):
    """Queue lyrics page should render the lyrics viewer shell."""
    response = client.get("/queue/lyrics")

    assert response.status_code == 200
    assert "Lyrics Viewer" in response.text
    assert 'id="lyrics-scroll-container"' in response.text
    assert 'id="queue-lyrics-chinese-toggle"' in response.text
    assert 'id="queue-lyrics-pinyin-toggle"' in response.text
    assert "/static/queue_lyrics.js" in response.text
    assert 'href="/queue"' in response.text
    assert 'id="lyrics-downgrade-btn"' in response.text
    assert 'id="lyrics-upgrade-hint"' in response.text

def test_queue_page_admin_shows_queue_as_controls(client):
    """Admin queue page should expose queue-as device controls and modal."""
    authenticate_admin_client(client)

    response = client.get("/queue")

    assert response.status_code == 200
    assert 'id="queue-as-settings-panel"' in response.text
    assert 'id="queue-as-enabled-toggle"' in response.text
    assert 'id="queue-as-modal"' in response.text
    assert 'id="queue-config-queue-as-panel"' in response.text
    assert response.text.index('href="/queue/lyrics"') < response.text.index('id="queue-as-settings-panel"')
    assert response.text.index('id="queue-as-settings-panel"') < response.text.index('id="search-results"')

def test_queue_page_renders_simplified_chinese_locale(client):
    """Queue page should use the selected frontend locale cookie."""
    client.cookies.set(LOCALE_COOKIE, "zh-CN")
    response = client.get("/queue")

    assert response.status_code == 200
    assert '<html class="dark" lang="zh-CN">' in response.text
    assert "卡拉 OK 队列" in response.text
    assert "搜索本地媒体库和 YouTube" in response.text
    assert 'id="language-select"' in response.text

def test_queue_page_renders_requester_label(client):
    """Queue page should render requester labels without template errors."""
    client.cookies.set("karaoke_singer", "Alex")
    created = client.post(
        "/api/queue/",
        json={"youtube_id": "queue-ui-requester", "title": "Requester UI", "is_karaoke": False},
    )
    assert created.status_code == 200

    response = client.get("/queue")

    assert response.status_code == 200
    assert "Requested by Alex" in response.text


def test_queue_page_name_help_uses_locale_docs_path(client):
    """The first-visit name prompt should link to the localized user guide."""
    client.cookies.set(LOCALE_COOKIE, "zh-CN")

    response = client.get("/queue")

    assert response.status_code == 200
    assert 'href="/help/zh/tasks/for-users/"' in response.text
    assert "第一次使用 Karaoke？查看用户指南。" in response.text

def test_queue_page_hides_left_controls_for_guests(client):
    """Guest queue cards should not render the left-side action column."""
    created = client.post(
        "/api/queue/",
        json={"youtube_id": "guest-left", "title": "Guest Left", "is_karaoke": False},
    ).json()

    db = TestingSessionLocal()
    try:
        row = db.query(QueueItem).filter(QueueItem.id == created["id"]).first()
        row.status = QueueStatus.PLAYING
        db.commit()
    finally:
        db.close()

    response = client.get("/queue")

    assert response.status_code == 200
    assert "queue-move-up-" not in response.text
    assert "queue-move-down-" not in response.text
    assert 'id="clear-all-btn"' not in response.text

def test_queue_page_shows_guest_remove_only_for_owned_items(client):
    """Guest queue page should render remove only for owned non-playing items."""
    client.cookies.set("karaoke_guest_id", "guest-owner")
    owned = client.post(
        "/api/queue/",
        json={"youtube_id": "guest-own-remove", "title": "Guest Owned", "is_karaoke": False},
    ).json()

    client.cookies.set("karaoke_guest_id", "guest-other")
    other = client.post(
        "/api/queue/",
        json={"youtube_id": "guest-other-remove", "title": "Guest Other", "is_karaoke": False},
    ).json()

    client.cookies.set("karaoke_guest_id", "guest-owner")
    response = client.get("/queue")

    assert response.status_code == 200
    assert f'onclick="removeSong(\'{owned["id"]}\')"' in response.text
    assert f'onclick="removeSong(\'{other["id"]}\')"' not in response.text

def test_queue_page_uses_dash_in_default_guest_name(client):
    """Default generated guest names should not contain spaces."""
    response = client.get("/queue")

    assert response.status_code == 200
    assert "`${window.KaraokeI18n?.t('common.guest') || 'Guest'}-${Math.floor(1000 + Math.random() * 9000)}`" in response.text

def test_language_route_sets_cookie_and_redirects_locally(client):
    """Language selection should persist in a cookie and return to the requested page."""
    response = client.post(
        "/language",
        data={"language": "zh-CN", "next": "/media"},
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert response.headers["location"] == "/media"
    assert response.cookies.get(LOCALE_COOKIE) == "zh-CN"

def test_language_route_rejects_external_redirect_targets(client):
    """Language route should not redirect to external URLs."""
    response = client.post(
        "/language",
        data={"language": "zh-CN", "next": "https://example.com/phish"},
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert response.headers["location"] == "/queue"

def test_locale_catalogs_have_matching_keys():
    """Every supported locale should expose the same UI translation keys."""
    locale_dir = Path("locales")
    locales = [f.stem for f in locale_dir.glob("*.json")]
    english_keys = set(json.loads((locale_dir / "en.json").read_text(encoding="utf-8")))
    for locale in locales:
        if locale == "en":
            continue
        path = locale_dir / f"{locale}.json"
        chinese_keys = set(json.loads(path.read_text(encoding="utf-8")))
        assert chinese_keys == english_keys, f"Locale {locale} has mismatched keys"

def test_queue_page_shows_admin_queue_controls(client):
    """Admin queue page should show destructive queue controls."""
    authenticate_admin_client(client)
    client.post(
        "/api/queue/",
        json={"youtube_id": "admin-ui-del", "title": "Admin UI Delete", "is_karaoke": False},
    )

    response = client.get("/queue")

    assert response.status_code == 200
    assert 'id="clear-all-btn"' in response.text
    assert 'onclick="removeSong(\'' in response.text
    assert response.text.count('onclick="removeSong(\'') == 1
    assert "queue-move-up-" in response.text
    assert "queue-move-down-" in response.text
    assert "skipToSong(" not in response.text
    assert 'aria-label="Stage"' in response.text
    assert 'aria-label="Settings"' in response.text
    assert 'aria-label="Media"' in response.text
    assert 'aria-label="Upload"' not in response.text

def test_stage_page_requires_admin(client):
    """Guest users should be redirected away from the stage page."""
    response = client.get("/stage", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/login"

def test_stage_page_loads_for_admin(client):
    """Test stage page renders for a valid admin session."""
    authenticate_admin_client(client)
    with patch(
        "routes.pages.stage_lobby_service.resolve_lobby_media_url",
        return_value="/media/stage-lobby-fallback.mp4",
    ):
        response = client.get("/stage")
    assert response.status_code == 200
    assert b"Stage" in response.content
    assert b"Now Playing" in response.content
    assert b'id="stage-video-player"' in response.content
    assert b'stage-control-cluster--transport' in response.content
    assert b'stage-control-label' in response.content
    assert b'id="stage-playbar-slider"' in response.content
    assert b'stage-vocals-volume-slider' in response.content
    assert b'id="stage-ios-vocals-warning"' in response.content
    assert b'Guide vocals disabled on iPhone/iPad' in response.content
    assert b'stage-fullscreen-button' in response.content
    assert b'id="stage-shortcuts-btn"' in response.content
    assert b'id="stage-shortcuts-panel"' in response.content
    assert b'id="stage-lyrics-settings-btn"' in response.content
    assert b'id="stage-lyrics-settings-panel"' in response.content
    assert b'aria-label="Open lyrics style documentation"' in response.content
    assert b'href="/help/tasks/stage-and-branding/#customize-the-stage-display"' in response.content
    assert b'id="stage-display-name"' in response.content
    assert b'id="stage-lyrics-custom-font-preview"' not in response.content
    assert b'id="stage-lyrics-preset-select"' in response.content
    assert b'id="stage-lyrics-preset-name"' in response.content
    assert b'id="stage-lyrics-preset-apply"' in response.content
    assert b'id="stage-lyrics-preset-create"' in response.content
    assert b'id="stage-lyrics-preset-update"' in response.content
    assert b'id="stage-lyrics-preset-delete"' in response.content
    assert b'id="stage-lyrics-settings-file"' in response.content
    assert b'id="stage-lyrics-export-btn"' in response.content
    assert b'id="stage-lyrics-import-btn"' in response.content
    assert re.search(rb'id="stage-lyrics-overlay"[^>]*class="[^"]*\bhidden\b', response.content)
    assert b"/static/stage-lyrics.js" in response.content
    assert b"/static/stage.css" in response.content
    assert b"/static/stage.js" in response.content
    assert b"window.KaraokeStageConfig" in response.content
    assert b'aria-label="Fullscreen"' in response.content


def test_stage_styles_only_show_cdg_canvas_in_cdg_mode():
    """The inactive CDG canvas must not compete with normal lyrics for width."""
    stylesheet = Path("static/stage.css").read_text(encoding="utf-8")
    default_rule = re.search(r"\.stage-cdg-canvas\s*\{([^}]*)\}", stylesheet)
    active_rule = re.search(
        r"\.stage-lyrics-overlay--cdg\s+\.stage-cdg-canvas\s*\{([^}]*)\}",
        stylesheet,
    )
    hidden_lyrics_rule = re.search(
        r"\.stage-lyrics-overlay--cdg\s+\.stage-lyrics-lines\s*\{([^}]*)\}",
        stylesheet,
    )

    assert default_rule is not None
    assert active_rule is not None
    assert hidden_lyrics_rule is not None
    assert "display: none;" in default_rule.group(1)
    assert "display: block;" in active_rule.group(1)
    assert "display: none;" in hidden_lyrics_rule.group(1)


def test_stage_page_renders_client_qr_controls(client):
    """Stage page should render client-side QR customization controls."""
    authenticate_admin_client(client)
    with patch(
        "routes.pages.stage_lobby_service.resolve_lobby_media_url",
        return_value="/media/stage-lobby-fallback.mp4",
    ):
        response = client.get("/stage")
    assert response.status_code == 200
    assert b'id="stage-qr-close-btn"' in response.content
    assert b'id="stage-qr-size-decrease-btn"' in response.content
    assert b'id="stage-qr-size-increase-btn"' in response.content
    stage_script = Path("static/stage.js").read_text(encoding="utf-8")
    assert "karaoke.stage.qrDisplay" in stage_script
    assert 'new URL(window.KaraokeURLs.appUrl("/queue"), window.location.origin).href' in stage_script
    assert "return window.location.hostname;" not in stage_script
    assert b"SERVER_STAGE_QR_SIZE" not in response.content
    assert b"SERVER_STAGE_QR_POSITION" not in response.content

def test_stage_page_renders_audio_mode_for_current_mp3(client, tmp_path):
    """Stage page should bootstrap audio-mode playback for current MP3 items."""
    original_media = settings.media_path
    original_cache = settings.cache_path
    authenticate_admin_client(client)
    try:
        settings.media_path = tmp_path / "media"
        settings.cache_path = tmp_path / "cache"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        settings.cache_path.mkdir(parents=True, exist_ok=True)

        media_file = settings.media_path / "stage-song.mp3"
        media_file.write_bytes(b"audio")
        thumb_path = MediaThumbnailService.thumbnail_path_for_media_file(media_file)
        thumb_path.parent.mkdir(parents=True, exist_ok=True)
        thumb_path.write_bytes(b"thumb")

        with TestingSessionLocal() as db:
            media_item = MediaItem(
                title="Stage Audio",
                artist="Stage Artist",
                media_path="/media/stage-song.mp3",
                missing=False,
            )
            db.add(media_item)
            db.flush()
            db.add(
                QueueItem(
                    media_id=media_item.id,
                    position=1000,
                    requested_karaoke=False,
                    status=QueueStatus.PLAYING,
                )
            )
            db.commit()

        with patch(
            "routes.pages.stage_lobby_service.resolve_lobby_media_url",
            return_value="/media/stage-lobby-fallback.mp4",
        ):
            response = client.get("/stage")

        assert response.status_code == 200
        assert b'id="stage-audio-player"' in response.content
        assert b'id="stage-audio-hero"' in response.content
        assert MediaThumbnailService.thumbnail_url_for_media_file(media_file).encode("utf-8") in response.content
        assert re.search(
            rb'<video[^>]*id="stage-video-player"[\s\S]*?<source src="" type="video/mp4">',
            response.content,
        )
    finally:
        settings.media_path = original_media
        settings.cache_path = original_cache

def test_playback_page_is_removed(client):
    """Legacy playback page should no longer be exposed."""
    response = client.get("/playback")
    assert response.status_code == 404

def test_settings_page_requires_admin(client):
    """Settings page should redirect non-admin guests to admin login."""
    response = client.get("/settings", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/login"

def test_settings_page_loads_for_admin(client):
    """Test settings page renders for a valid admin session."""
    authenticate_admin_client(client)
    response = client.get("/settings")
    assert response.status_code == 200
    assert b"Settings" in response.content
    assert b"Admin session" in response.content
    assert b"Log out" in response.content
    assert b">Save<" in response.content
    assert b">Check Demucs<" in response.content
    assert 'href="/help/configuration/settings/"' in response.text
    assert 'href="/help/configuration/karaoke-processing/"' in response.text
    assert 'href="/help/configuration/whisperx-lyrics/"' in response.text
    assert 'href="/help/configuration/application-paths/"' in response.text
    assert 'href="/help/configuration/downloads/"' in response.text
    assert 'href="/help/configuration/stage/"' in response.text
    assert 'href="/help/configuration/tools/"' in response.text
    assert 'aria-label="Open documentation"' in response.text
    assert response.text.count('data-settings-section=') == 6
    assert response.text.count('data-settings-docs-link') == 6
    assert response.text.count('target="_blank"') == 6
    assert 'data-settings-section="processing"' in response.text
    assert 'data-settings-section="whisperx"' in response.text
    assert 'data-settings-section="paths"' in response.text
    assert 'data-settings-section="downloads"' in response.text
    assert 'data-settings-section="stage"' in response.text
    assert 'data-settings-section="tools"' in response.text
    assert 'id="ffmpeg_path"' in response.text
    assert 'id="check-proxy-info-btn"' in response.text
    assert 'id="ytdlp_video_codec"' in response.text
    assert 'id="ffmpeg_audio_codec"' in response.text
    assert b"Admin Access" not in response.content
    assert 'aria-label="Settings"' in response.text
    assert 'aria-label="Media"' in response.text
    assert 'aria-label="Upload"' not in response.text
    assert "shield_person" not in response.text


def test_settings_page_uses_localized_docs_path_for_zh(client):
    """Settings docs button should follow the active locale."""
    authenticate_admin_client(client)

    client.cookies.set(LOCALE_COOKIE, "zh-CN")
    response = client.get("/settings")

    assert response.status_code == 200
    assert 'href="/help/zh/configuration/settings/"' in response.text
    assert 'aria-label="打开文档"' in response.text


def test_build_docs_url_uses_primary_language_slug():
    """Docs URLs should stay locale-driven and root English at /help/."""
    assert build_docs_url("en") == "/help/"
    assert build_docs_url("zh-CN") == "/help/zh/"
    assert build_docs_url("fr-FR") == "/help/fr/"
    assert build_docs_url("en", "getting-started/overview") == "/help/getting-started/overview/"

def test_admin_login_rejects_invalid_credentials(client):
    """Admin login should not grant access without valid DB credentials."""
    response = client.post(
        "/login",
        data={"type": "admin", "username": "admin", "password": "wrong-password"},
    )

    assert response.status_code == 401
    assert ADMIN_SESSION_COOKIE not in response.cookies
    assert "Invalid admin username or password" in response.text


def test_admin_login_throttles_before_password_verification(client, monkeypatch):
    """The next attempt is rejected before the expensive verifier runs."""
    with patch.object(auth_service, "authenticate_admin", return_value=None) as verify:
        for _ in range(10):
            response = client.post(
                "/login",
                data={"type": "admin", "username": "Admin", "password": "wrong"},
            )
            assert response.status_code == 401

        response = client.post(
            "/login",
            data={"type": "admin", "username": "admin", "password": "wrong"},
        )

    assert response.status_code == 429
    assert response.headers["retry-after"]
    assert "Too many sign-in attempts" in response.text
    assert verify.call_count == 10


def test_admin_login_uses_trusted_forwarded_client_address(client, monkeypatch):
    """Different clients behind one trusted proxy get separate IP budgets."""
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "172.23.0.5")
    server = Config(app, log_config=None)
    server.load()

    with TestClient(server.loaded_app, client=("172.23.0.5", 50000)) as proxy_client:
        with patch.object(auth_service, "authenticate_admin", return_value=None) as verify:
            for _ in range(10):
                response = proxy_client.post(
                    "/login",
                    data={"type": "admin", "username": "admin", "password": "wrong"},
                    headers={"X-Forwarded-For": "198.51.100.10"},
                )
                assert response.status_code == 401

            blocked = proxy_client.post(
                "/login",
                data={"type": "admin", "username": "admin", "password": "wrong"},
                headers={"X-Forwarded-For": "198.51.100.10"},
            )
            other_client = proxy_client.post(
                "/login",
                data={"type": "admin", "username": "admin", "password": "wrong"},
                headers={"X-Forwarded-For": "198.51.100.11"},
            )

    assert blocked.status_code == 429
    assert other_client.status_code == 401
    assert verify.call_count == 11


def test_admin_login_worker_cap_rejects_before_verification(client, monkeypatch):
    """A full verifier pool rejects new admin attempts without hashing."""
    monkeypatch.setattr("routes.pages._admin_login_slots", threading.BoundedSemaphore(0))
    with patch.object(auth_service, "authenticate_admin") as verify:
        response = client.post(
            "/login",
            data={"type": "admin", "username": "admin", "password": "wrong"},
        )

    assert response.status_code == 429
    assert response.headers["retry-after"] == "1"
    verify.assert_not_called()


def test_admin_login_verification_runs_off_request_thread(client):
    """Password verification runs in a worker thread."""
    verifier_has_event_loop = []

    def verify(*_args):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            verifier_has_event_loop.append(False)
        else:
            verifier_has_event_loop.append(True)
        return None

    with patch.object(auth_service, "authenticate_admin", side_effect=verify):
        response = client.post(
            "/login",
            data={"type": "admin", "username": "admin", "password": "wrong"},
        )

    assert response.status_code == 401
    assert verifier_has_event_loop == [False]


def test_guest_identification_does_not_use_admin_login_limit(client):
    for _ in range(11):
        response = client.post(
            "/login",
            data={"type": "guest", "username": "Singer"},
            follow_redirects=False,
        )
        assert response.status_code == 302
        assert response.headers["location"] == "/queue"

def test_login_page_is_admin_only(client):
    """Login page should not show guest identification controls."""
    response = client.get("/login")

    assert response.status_code == 200
    assert 'id="admin-form"' in response.text
    assert 'id="guest-form"' not in response.text
    assert "Guest" not in response.text
    assert "Continue to guest queue" in response.text

def test_admin_login_sets_db_backed_session_cookie(client):
    """Valid admin login should create an HttpOnly admin session cookie."""
    with TestingSessionLocal() as db:
        AuthService().create_or_update_admin(
            db, "Admin", "correct horse battery staple"
        )

    response = client.post(
        "/login",
        data={
            "type": "admin",
            "username": "admin",
            "password": "correct horse battery staple",
        },
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert response.headers["location"] == "/queue"
    assert ADMIN_SESSION_COOKIE in response.cookies
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "samesite=lax" in response.headers["set-cookie"].lower()

def test_logout_deletes_admin_session(client):
    """Logout should remove the persisted admin session."""
    service = AuthService()
    with TestingSessionLocal() as db:
        admin = service.create_or_update_admin(
            db, "admin", "correct horse battery staple"
        )
        token, _ = service.create_admin_session(db, admin)

    client.cookies.set(ADMIN_SESSION_COOKIE, token)
    settings_response = client.get("/settings")
    assert 'action="/logout" method="post"' in settings_response.text
    csrf_token = service.logout_csrf_token(token)

    get_response = client.get("/logout", follow_redirects=False)
    assert get_response.status_code == 405
    with TestingSessionLocal() as db:
        assert service.get_admin_for_session(db, token) is not None

    invalid_response = client.post("/logout", data={"csrf_token": "wrong"})
    assert invalid_response.status_code == 403
    with TestingSessionLocal() as db:
        assert service.get_admin_for_session(db, token) is not None

    response = client.post(
        "/logout", data={"csrf_token": csrf_token}, follow_redirects=False
    )

    assert response.status_code == 302
    assert response.headers["location"] == "/login"
    assert "max-age=0" in response.headers["set-cookie"].lower()
    with TestingSessionLocal() as db:
        assert service.get_admin_for_session(db, token) is None

def test_access_restricted_page_loads(client):
    """Test access restricted page renders."""
    response = client.get("/access-restricted")
    assert response.status_code == 200
    assert b"Access denied" in response.content
    assert b"Access restricted" not in response.content
    assert b"Your current IP address is not authorized" in response.content
    assert b'href="/queue"' in response.content
    assert b"Try again" in response.content

def test_access_restricted_page_has_no_external_resources(client):
    """The recovery page must render even when every asset endpoint is denied."""
    class ResourceParser(HTMLParser):
        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            assert not attrs.get("src")
            assert not attrs.get("srcset")
            if tag == "link":
                assert attrs.get("rel") == "icon"
                assert attrs.get("href", "").startswith("data:")
            assert tag not in {"script", "iframe", "object", "embed"}

    response = client.get("/access-restricted")
    assert response.status_code == 200
    ResourceParser().feed(response.text)
    assert "<style>" in response.text
    assert "url(" not in response.text
    assert "@import" not in response.text
    assert "fonts.googleapis.com" not in response.text


def test_app_startup_triggers_media_scan():
    """Application lifespan should run media library scan on startup."""
    with patch(
        "main.media_library_sync_service.scan_library",
        return_value={
            "scanned_files": 0,
            "created": 0,
            "marked_missing": 0,
            "restored": 0,
            "sidecars_updated": 0,
            "skipped_rows": 0,
        },
    ) as mock_scan:
        with TestClient(app) as startup_client:
            response = startup_client.get("/health")
            assert response.status_code == 200

    assert mock_scan.called


def test_static_assets_force_revalidation(client):
    """App scripts must revalidate so an update never pairs new HTML with stale JS."""
    response = client.get("/static/settings.js")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    etag = response.headers["etag"]

    revalidated = client.get("/static/settings.js", headers={"If-None-Match": etag})
    assert revalidated.status_code == 304
