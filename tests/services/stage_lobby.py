from .common import *



def test_stage_lobby_service_uses_configured_media_when_present(tmp_path):
    """Configured lobby media URL should be used when the file exists."""
    service = StageLobbyService()
    original_media = settings.media_path
    original_lobby = settings.stage_lobby_media_path
    try:
        settings.media_path = tmp_path / "media"
        settings.media_path.mkdir(parents=True, exist_ok=True)
        lobby_file = settings.media_path / "custom-lobby.mp4"
        lobby_file.write_text("lobby", encoding="utf-8")
        settings.stage_lobby_media_path = "/media/custom-lobby.mp4"

        resolved = service.resolve_lobby_media_url()
        assert resolved == "/media/custom-lobby.mp4"
    finally:
        settings.media_path = original_media
        settings.stage_lobby_media_path = original_lobby


@pytest.mark.parametrize("configured", ["", "/media/missing-lobby.mp4"])
def test_stage_lobby_uses_bundled_music(tmp_path, monkeypatch, configured):
    monkeypatch.setattr(settings, "media_path", tmp_path)
    monkeypatch.setattr(settings, "stage_lobby_media_path", configured)
    (tmp_path / "stage-lobby-fallback.mp4").touch()

    assert StageLobbyService().resolve_lobby_media_url() == "/static/stage-lobby.mp4"
