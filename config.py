"""Application configuration."""
import sys
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_base_path(value: str | None) -> str:
    """Normalize an optional URL path prefix for reverse-proxy deployments."""
    raw = (value or "").strip()
    if raw in {"", "/"}:
        return ""
    if "?" in raw or "#" in raw or any(char.isspace() for char in raw):
        raise ValueError("KARAOKE_BASE_PATH must be a URL path without query, fragment, or spaces")
    if not raw.startswith("/"):
        raw = f"/{raw}"
    raw = raw.rstrip("/")
    parts = [part for part in raw.split("/") if part]
    if any(part in {".", ".."} for part in parts):
        raise ValueError("KARAOKE_BASE_PATH must not contain path traversal segments")
    if "//" in raw:
        raise ValueError("KARAOKE_BASE_PATH must not contain empty path segments")
    return raw


def find_executable(name: str) -> str:
    """
    Find executable, preferring venv version.
    
    Args:
        name: Executable name (e.g., 'yt-dlp')
    
    Returns:
        Path to executable
    """
    # Check venv first
    venv_bin = Path(sys.prefix) / "bin" / name
    if venv_bin.exists():
        return str(venv_bin)
    
    # Fallback to system PATH
    import shutil
    system_path = shutil.which(name)
    if system_path:
        return system_path
    
    # Last resort: return name and hope it's in PATH
    return name


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    karaoke_base_path: str = ""

    # Media paths
    media_path: Path = Path("/tmp/karaoke_media")
    cache_path: Path = Path("/tmp/karaoke_cache")
    processing_max_workers: int = Field(
        default=2,
        validation_alias="KARAOKE_PROCESSING_MAX_WORKERS",
        ge=1,
    )
    max_upload_bytes: int = Field(
        default=2 * 1024 * 1024 * 1024,
        validation_alias="KARAOKE_MAX_UPLOAD_BYTES",
        ge=1,
    )
    upload_min_free_bytes: int = Field(
        default=1024 * 1024 * 1024,
        validation_alias="KARAOKE_UPLOAD_MIN_FREE_BYTES",
        ge=0,
    )

    # External services
    demucs_api_url: str = "http://localhost:8001"
    demucs_api_key: str = ""
    demucs_model: str = "htdemucs"
    demucs_device: str = "cuda"
    demucs_output_format: str = "mp3"
    demucs_mp3_bitrate: int = 320
    separation_backend: str = "demucs"
    sherpa_spleeter_model: str = "fp16"
    demucs_direct_media_max_mb: int = 500
    demucs_poll_interval_seconds: float = 1.0
    whisperx_transcription_model: str = "tiny"
    whisperx_align_language: str = "en"
    whisperx_detect_language: bool = False
    whisperx_use_synced_lyrics: bool = False
    whisperx_preload_models: str = "transcription=tiny,align=en"
    betterlyrics_api_url: str = "https://lyrics-api.boidu.dev"
    betterlyrics_api_key: str = ""
    binilyrics_api_url: str = "https://lrc.red/api/v1"
    kugou_lyrics_api_url: str = "https://lyrics.kugou.com"
    lyricsplus_api_url: str = "https://lyricsplus.binimum.org"
    lrclib_api_url: str = "https://lrclib.net"
    # Optional registered-app credentials (https://lrclib.net/developers); raise LRCLIB rate limits.
    lrclib_app_id: str = ""
    lrclib_api_key: str = ""
    musixmatch_token: str = ""
    lyrics_ttml_storage_url: str = "https://lyrics-storage.binimum.org"
    lyrics_ttml_upgrade_timeout_seconds: float = 3.0
    lastfm_api_key: str = ""
    # Online metadata fallback for uncertain YouTube title parses (env only).
    metadata_inference_online: bool = True
    metadata_inference_budget_seconds: float = 3.0
    metadata_provider_deezer_enabled: bool = True
    metadata_provider_lrclib_enabled: bool = True
    metadata_provider_ytmusic_enabled: bool = False

    # Database
    database_url: str = "sqlite:///./karaoke.db"

    # External tools (will be resolved to full paths)
    ytdlp_path: str = "yt-dlp"
    ytdlp_deno_path: str = ""
    ytdlp_proxy_url: str = ""
    ytdlp_video_resolution: str = "default"
    ytdlp_video_codec: str = ""
    concurrent_ytdlp_search_enabled: bool = False
    lyrics_provider_netease_enabled: bool = True
    lyrics_provider_lrclib_enabled: bool = True
    lyrics_provider_betterlyrics_enabled: bool = False
    lyrics_provider_binilyrics_enabled: bool = False
    lyrics_provider_kugou_enabled: bool = False
    lyrics_provider_lyricsplus_enabled: bool = False
    lyrics_provider_custom_paths: str = ""
    # Provider tried alone first; the rest run as fallbacks (see services/lyrics_provider_config.py).
    lyrics_provider_primary: str = "musixmatch"
    # JSON list of {"name", "enabled"} in fallback order; empty = discovery order.
    lyrics_provider_order: str = ""
    ffsubsync_path: str = "ffsubsync"
    ffsubsync_timeout_seconds: int = 300
    ffmpeg_path: str = "ffmpeg"
    ffmpeg_audio_codec: str = ""

    # Logging
    log_level: str = "INFO"
    log_dir: Path = Path("./logs")
    log_file_name: str = "karaoke.log"
    log_max_bytes: int = 5_242_880  # 5 MB
    log_backup_count: int = 5
    log_format: str = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
    log_to_file_in_reload: bool = False
    stage_qr_url: str = ""
    stage_lobby_media_path: str = ""
    stage_vocals_volume_default: float = 1.0
    
    # WebSocket
    ws_heartbeat_interval: int = 30

    # Locale
    enabled_locales: str = "en"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.karaoke_base_path = normalize_base_path(self.karaoke_base_path)
        # Resolve executable paths on initialization
        if '/' not in self.ytdlp_path:
            self.ytdlp_path = find_executable(self.ytdlp_path)
        self.ffmpeg_path = find_executable(self.ffmpeg_path.split('/')[-1])

    def ensure_paths(self):
        """Create required directories if they don't exist."""
        self.media_path.mkdir(parents=True, exist_ok=True)
        self.cache_path.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)


settings = Settings()
EXPLICIT_SETTINGS_FIELDS = frozenset(settings.model_fields_set)
