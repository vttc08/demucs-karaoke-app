"""Pytest configuration."""
import sys
from pathlib import Path

import pytest

# Add project root to Python path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))


@pytest.fixture(autouse=True)
def fast_websocket_heartbeat():
    """Keep WebSocket integration tests from waiting on the production heartbeat interval."""
    from config import settings

    original_interval = settings.ws_heartbeat_interval
    original_ytdlp_video_codec = settings.ytdlp_video_codec
    original_ffmpeg_audio_codec = settings.ffmpeg_audio_codec
    original_separation_backend = settings.separation_backend
    original_sherpa_spleeter_model = settings.sherpa_spleeter_model
    settings.ws_heartbeat_interval = 1
    settings.ytdlp_video_codec = ""
    settings.ffmpeg_audio_codec = ""
    try:
        yield
    finally:
        settings.ws_heartbeat_interval = original_interval
        settings.ytdlp_video_codec = original_ytdlp_video_codec
        settings.ffmpeg_audio_codec = original_ffmpeg_audio_codec
        settings.separation_backend = original_separation_backend
        settings.sherpa_spleeter_model = original_sherpa_spleeter_model


@pytest.fixture(autouse=True)
def offline_metadata_inference(monkeypatch):
    """Never call real metadata providers from tests; opt in with fake providers.

    Also resets the process-wide LRCLIB cache and provider cooldowns so tests
    cannot leak cached responses or rate-limit state into each other.
    """
    from config import settings
    from services.lyrics_provider_loader import clear_custom_provider_cache
    from services.lyrics_resolver import reset_lyrics_provider_health
    from services.metadata_providers import reset_metadata_provider_state

    monkeypatch.setattr(settings, "metadata_inference_online", False)
    # Provider order/primary may be persisted in a developer DB; tests start from defaults.
    monkeypatch.setattr(settings, "lyrics_provider_order", "")
    monkeypatch.setattr(settings, "lyrics_provider_primary", "musixmatch")
    # A developer .env may hold real LRCLIB credentials or enable ytmusic; tests start from defaults.
    monkeypatch.setattr(settings, "lrclib_app_id", "")
    monkeypatch.setattr(settings, "lrclib_api_key", "")
    monkeypatch.setattr(settings, "metadata_provider_ytmusic_enabled", False)
    reset_metadata_provider_state()
    reset_lyrics_provider_health()
    clear_custom_provider_cache()
    yield
    reset_metadata_provider_state()
    reset_lyrics_provider_health()
    clear_custom_provider_cache()


@pytest.fixture
def tagged_mp3():
    from io import BytesIO
    from mutagen.easyid3 import EasyID3

    audio = BytesIO()
    tags = EasyID3()
    tags["title"] = "  夜   Song  "
    tags["artist"] = "Singer"
    tags.save(audio)
    return audio.getvalue()
