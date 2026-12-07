# Environment variables

DMKaraoke reads environment variables from a `.env` file, the operating-system environment, or a Docker `environment:` block. Use environment variables for deployment-specific values such as paths, service URLs, executable paths, and secrets.

The complete starting point is the [`.env.example` file](https://raw.githubusercontent.com/vttc08/demucs-karaoke-app/main/.env.example).

!!! warning "Protect secrets"

    Do not commit API tokens or service keys to a public repository. Keep secrets in a protected `.env` file, a systemd environment file with restricted permissions, or your container secret-management system.

## How configuration works

The main application loads values in this order:

1. Environment variables supplied by the process, Docker, or systemd.
2. Values from the local `.env` file.
3. Values saved in the application's runtime settings database.
4. Built-in application defaults.

An explicitly supplied environment variable takes precedence over a value saved from the Settings page after a restart. This is useful when a deployment must keep a path, service URL, executable, or other value fixed. Leave a variable unset when you want the Settings page and database value to control it.

Most boolean variables accept values such as `true`, `false`, `1`, `0`, `yes`, or `no`. Paths may be absolute or relative to the application directory unless noted otherwise. Byte limits use bytes, while timeouts and intervals use seconds.

The Docker Compose file supplies some application defaults directly through its `environment:` section. For a Linux or Windows installation, uncomment the corresponding variables in `.env` when you need to set them before startup.

## Main application

The following variables configure the main FastAPI application.

### Server and routing

| Variable | Default | Description |
| --- | --- | --- |
| `HOST` | `0.0.0.0` | Network address on which the application listens. `0.0.0.0` listens on all interfaces, which is normally required for Docker and LAN access. |
| `PORT` | `8000` | Port on which the application listens. |
| `KARAOKE_BASE_PATH` | empty | Optional URL prefix for a reverse proxy, such as `/karaoke`. Leave empty when the app is served at `/`. The proxy must preserve the prefix when forwarding requests. |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Comma-separated IP addresses or CIDR ranges of trusted reverse proxies. This Uvicorn setting controls whether `X-Forwarded-For` and `X-Forwarded-Proto` are accepted. See [client address behind a reverse proxy](../tasks/server-administration.md#client-address-behind-a-reverse-proxy). |
| `ENABLED_LOCALES` | `en` | Comma-separated locale codes available in the user interface, such as `en,zh-CN`. Use `zh-CN` for Simplified Chinese; `zh` alone is not sufficient. |

### Database and storage

| Variable | Default | Description |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./karaoke.db` | SQLAlchemy database URL. The default stores the SQLite database in the application directory. Docker normally sets this to a path under `/data`. |
| `MEDIA_PATH` | `/tmp/karaoke_media` | Directory for downloaded, uploaded, and processed media. The application creates it when needed, and the running user must be able to read and write it. |
| `CACHE_PATH` | `/tmp/karaoke_cache` | Directory for temporary downloads, processing output, thumbnails, and other cache files. |
| `KARAOKE_PROCESSING_MAX_WORKERS` | `2` | Maximum number of main-application processing tasks that may run at the same time. |
| `KARAOKE_MAX_UPLOAD_BYTES` | `2147483648` (2 GiB) | Maximum size of an uploaded file or expanded ZIP import. |
| `KARAOKE_UPLOAD_MIN_FREE_BYTES` | `1073741824` (1 GiB) | Minimum free space required before accepting an upload. |

### Lyrics providers and languages

| Variable | Default | Description |
| --- | --- | --- |
| `MUSIXMATCH_TOKEN` | empty | Musixmatch token used by the lyrics provider. |
| `LASTFM_API_KEY` | empty | Optional Last.fm API key, used as one more source when guessing the title and artist. From December 1, 2026, keys only work with Last.fm Pro; a rejected key is skipped and the other sources keep working. |
| `LRCLIB_API_URL` | `https://lrclib.net` | Base URL for the LRCLIB lyrics provider. |
| `LRCLIB_APP_ID` | empty | Optional app ID of a [registered LRCLIB application](https://lrclib.net/developers). Raises the LRCLIB rate limit. |
| `LRCLIB_API_KEY` | empty | Optional API key of a server-side LRCLIB application. Raises the rate limit much further. Keep it secret. If LRCLIB rejects the ID or key, the app logs a warning and continues without them. |
| `LYRICS_TTML_STORAGE_URL` | `https://lyrics-storage.binimum.org` | Service URL used for optional TTML upgrades to supported synced lyrics. |
| `LYRICS_TTML_UPGRADE_TIMEOUT_SECONDS` | `3.0` | Maximum time to wait for a TTML upgrade. The original lyrics result remains available if the upgrade times out. |
| `LYRICS_PROVIDER_CUSTOM_PATHS` | empty | Optional comma-separated list of Python files or directories containing custom lyrics-provider modules. Directories are scanned for top-level `.py` files, and files are reloaded when they change. |
| `LYRICS_PROVIDER_PRIMARY` | `musixmatch` | Provider tried first. Usually set in **Settings > Downloads > Lyrics Providers**. |
| `LYRICS_PROVIDER_ORDER` | empty | JSON list of `{"name": ..., "enabled": ...}` setting the order of the other providers. Usually set in Settings. |
| `LYRICS_PROVIDER_BETTERLYRICS_ENABLED` | `false` | Initial enabled state. A saved provider toggle takes precedence. |
| `LYRICS_PROVIDER_BINILYRICS_ENABLED` | `false` | Initial enabled state. A saved provider toggle takes precedence. |
| `BETTERLYRICS_API_URL` | `https://lyrics-api.boidu.dev` | Base URL of a compatible Better Lyrics instance. |
| `BETTERLYRICS_API_KEY` | — | Optional server-side Better Lyrics API key. |
| `BINILYRICS_API_URL` | `https://lrc.red/api/v1` | BiniLyrics search endpoint. Lyric files must use the same origin. |
| `LYRICS_PROVIDER_KUGOU_ENABLED` | `false` | Initial enabled state. A saved provider toggle takes precedence. |
| `LYRICS_PROVIDER_LYRICSPLUS_ENABLED` | `false` | Initial enabled state. A saved provider toggle takes precedence. |
| `KUGOU_LYRICS_API_URL` | `https://lyrics.kugou.com` | KuGou lyrics API base URL. |
| `LYRICSPLUS_API_URL` | `https://lyricsplus.binimum.org` | Base URL of a compatible LyricsPlus instance. |
| `LYRICS_PROVIDER_NETEASE_ENABLED` | `true` | Enables the NetEase lyrics provider. `false` disables it even when it is enabled in the provider list. |
| `LYRICS_PROVIDER_LRCLIB_ENABLED` | `true` | Enables the LRCLIB lyrics provider. `false` disables it even when it is enabled in the provider list. |

### Song title and artist detection

The app first works out the song title and artist from the YouTube video title on its own. When it isn't sure (for example, it can't tell which part is the artist), it checks online music databases. None of them need an API key.

| Variable | Default | Description |
| --- | --- | --- |
| `METADATA_INFERENCE_ONLINE` | `true` | Check online sources when the title can't be read with confidence. Set to `false` to only use the video title. |
| `METADATA_INFERENCE_BUDGET_SECONDS` | `3.0` | Maximum time to spend on the online check. After that, the app goes with its own guess. |
| `METADATA_PROVIDER_DEEZER_ENABLED` | `true` | Use Deezer search. |
| `METADATA_PROVIDER_LRCLIB_ENABLED` | `true` | Use LRCLIB search. Also needs `LYRICS_PROVIDER_LRCLIB_ENABLED`. |
| `METADATA_PROVIDER_YTMUSIC_ENABLED` | `false` | Use YouTube Music search. It relies on an unofficial API that can stop working without notice; if it does, the other sources are still used. |

### Demucs and karaoke processing

These variables control how the main application connects to and requests work from the separate Demucs service. The service itself has additional variables documented below.

| Variable | Default | Description |
| --- | --- | --- |
| `DEMUCS_API_URL` | `http://localhost:8001` | URL of the Demucs service. In Docker Compose this is commonly `http://demucs:8001`; for a remote service, use its reachable HTTP URL. |
| `DEMUCS_API_KEY` | empty | Optional shared API key. Set the same value on the main application and Demucs service when the service is exposed beyond a trusted network. |
| `DEMUCS_MODEL` | `htdemucs` | Demucs model requested for vocal separation. |
| `DEMUCS_DEVICE` | `cuda` | Processing device requested from Demucs. Use `cpu` when CUDA is unavailable. |
| `DEMUCS_OUTPUT_FORMAT` | `mp3` | Output format requested from Demucs. Supported values are `mp3` and `wav`. |
| `DEMUCS_MP3_BITRATE` | `320` | MP3 bitrate in kbps when the selected output format is MP3. |
| `SEPARATION_BACKEND` | `demucs` | Separation backend requested from Demucs. Supported values are `demucs` and `sherpa_spleeter`. |
| `SHERPA_SPLEETER_MODEL` | `fp16` | Sherpa+Spleeter model variant when `SEPARATION_BACKEND=sherpa_spleeter`. Supported values are `fp16`, `int8`, and `fp32`. |
| `DEMUCS_DIRECT_MEDIA_MAX_MB` | `500` | Maximum media size, in MB, for direct processing without first copying the media into the normal workflow. |
| `DEMUCS_POLL_INTERVAL_SECONDS` | `1.0` | Interval between polls while waiting for a remote Demucs task. |
| `WHISPERX_TRANSCRIPTION_MODEL` | `tiny` | WhisperX transcription model requested for lyric alignment. |
| `WHISPERX_ALIGN_LANGUAGE` | `en` | Language passed to WhisperX alignment. |
| `WHISPERX_DETECT_LANGUAGE` | `false` | Allows WhisperX to detect the transcription language instead of using the configured language. |
| `WHISPERX_USE_SYNCED_LYRICS` | `false` | Requests synced lyrics as part of WhisperX processing when supported by the workflow. |
| `WHISPERX_PRELOAD_MODELS` | `transcription=tiny,align=en` | Comma-separated WhisperX model preload specification sent to the Demucs service. |

### Downloads and external tools

| Variable | Default | Description |
| --- | --- | --- |
| `YTDLP_PATH` | `yt-dlp` | Path or executable name for yt-dlp. The application first checks the active virtual environment and then the system `PATH`. In Docker, use `/data/tools/yt-dlp` and keep `/data` on persistent storage so the Settings page can update yt-dlp without rebuilding the image. |
| `YTDLP_DENO_PATH` | empty | Optional path to Deno for yt-dlp external JavaScript execution. Leave empty unless a video requires it. |
| `YTDLP_PROXY_URL` | empty | Optional HTTP, HTTPS, SOCKS4, or SOCKS5 proxy URL for yt-dlp and related outbound requests. |
| `YTDLP_VIDEO_RESOLUTION` | `default` | Preferred video resolution. Supported values are `default`, `360`, `480`, `720`, `1080`, and `2160`. |
| `YTDLP_VIDEO_CODEC` | empty | Optional video codec preference. Leave empty for the default selection; `avc` is supported when a codec preference is needed. |
| `CONCURRENT_YTDLP_SEARCH_ENABLED` | `false` | Enables concurrent yt-dlp searches. This can increase outbound requests and resource use. |
| `FFMPEG_PATH` | `ffmpeg` | Path or executable name for FFmpeg. |
| `FFMPEG_AUDIO_CODEC` | empty | Optional audio codec preference. Leave empty for the default selection; `aac` is supported when a codec preference is needed. |

### Logging

| Variable | Default | Description |
| --- | --- | --- |
| `LOG_LEVEL` | `INFO` | Root logging level, such as `DEBUG`, `INFO`, `WARNING`, or `ERROR`. |
| `LOG_DIR` | `./logs` | Directory for the application log file. |
| `LOG_FILE_NAME` | `karaoke.log` | Log filename inside `LOG_DIR`. |
| `LOG_MAX_BYTES` | `5242880` (5 MB) | Maximum size of one log file before rotation. |
| `LOG_BACKUP_COUNT` | `5` | Number of rotated log files to retain. |
| `LOG_FORMAT` | <code>%(asctime)s &#124; %(levelname)s &#124; %(name)s &#124; %(message)s</code> | Python logging format string. |
| `LOG_TO_FILE_IN_RELOAD` | `false` | Enables file logging while running in reload mode. Leave disabled during normal development to avoid reload loops caused by log writes. |

### Stage and WebSocket behavior

| Variable | Default | Description |
| --- | --- | --- |
| `STAGE_QR_URL` | empty | URL encoded in the QR overlay displayed on the stage. |
| `STAGE_LOBBY_MEDIA_PATH` | empty | Optional `/media/...` or `/cache/...` path used for the lobby loop when the queue is empty. |
| `STAGE_VOCALS_VOLUME_DEFAULT` | `1.0` | Default vocals volume applied when the stage or queue page loads. Use a value from `0.0` to `1.0`. |
| `WS_HEARTBEAT_INTERVAL` | `30` | WebSocket heartbeat interval in seconds. The server uses this to detect stale browser connections. |

## Demucs service

The Demucs service reads its own environment file. By default it looks for `.env` inside `demucs_svc/`. Set `DEMUCS_ENV_FILE` when the service configuration should live at another path.

These variables configure the separate GPU or CPU processing service. Variables shared with the main application should normally use matching values.

### Service paths and access

| Variable | Default | Description |
| --- | --- | --- |
| `DEMUCS_ENV_FILE` | `demucs_svc/.env` | Path to the Demucs service environment file. This variable is read before the service loads its settings. |
| `DEMUCS_IO_ROOT` | `demucs_svc/io` | Root directory for incoming jobs and processed output. Relative paths are resolved from the `demucs_svc` directory. |
| `DEMUCS_API_KEY` | empty | Optional shared API key required by the main application. Use the same value as the main application's `DEMUCS_API_KEY`. |

### Processing and model settings

| Variable | Default | Description |
| --- | --- | --- |
| `DEMUCS_MODEL` | `htdemucs` | Demucs model loaded by the service. |
| `DEMUCS_DEVICE` | `cuda` | Device used by the service. Use `cpu` for CPU-only processing. |
| `DEMUCS_OUTPUT_FORMAT` | `wav` | Default output format produced by the service. |
| `DEMUCS_MP3_BITRATE` | `320` | MP3 bitrate in kbps when MP3 output is selected. |
| `SEPARATION_BACKEND` | `demucs` | Default separation backend. Supported values are `demucs` and `sherpa_spleeter`. |
| `SHERPA_SPLEETER_MODEL` | `fp16` | Sherpa+Spleeter model variant. Supported values are `fp16`, `int8`, and `fp32`. |
| `SHERPA_SPLEETER_MODEL_ROOT` | `demucs_svc/model_data/sherpa_spleeter` | Directory where Sherpa+Spleeter models are stored. Relative paths are resolved from `demucs_svc`. |
| `SHERPA_SPLEETER_NUM_THREADS` | up to `8` | Number of CPU threads used by Sherpa+Spleeter. The default is limited by the host CPU count. |
| `SHERPA_SPLEETER_FFMPEG_PATH` | `ffmpeg` | Path or executable name for FFmpeg used by Sherpa+Spleeter. |
| `WHISPERX_TRANSCRIPTION_MODEL` | `tiny` | WhisperX transcription model used by the service. |
| `WHISPERX_ALIGN_LANGUAGE` | `en` | Default language used for WhisperX alignment. |
| `WHISPERX_DETECT_LANGUAGE` | `false` | Enables language detection for WhisperX transcription. |
| `WHISPERX_USE_SYNCED_LYRICS` | `false` | Uses supplied synced lyrics when running the alignment workflow. |
| `WHISPERX_PRELOAD_MODELS` | `transcription=tiny,align=en` | Models requested during service startup preload. |

### Resource limits and cleanup

| Variable | Default | Description |
| --- | --- | --- |
| `DEMUCS_MAX_CONCURRENT_JOBS` | `1` | Maximum number of separation jobs processed at the same time. Keeping this at `1` helps avoid GPU memory contention. |
| `DEMUCS_MAX_UPLOAD_BYTES` | `2147483648` (2 GiB) | Maximum incoming upload size accepted by the service. |
| `DEMUCS_MIN_FREE_BYTES` | `1073741824` (1 GiB) | Minimum free space required before accepting another upload. |
| `DEMUCS_GC_INTERVAL_SECONDS` | `600` | Interval between scheduled GPU-memory cleanup checks. |
| `DEMUCS_GC_LOW_FREE_VRAM_BYTES` | `2147483648` (2 GiB) | Free-VRAM threshold that triggers additional cleanup. |

## Example configurations

### Minimal local application

```dotenv
HOST=0.0.0.0
PORT=8000
MEDIA_PATH=/srv/karaoke/media
CACHE_PATH=/srv/karaoke/cache
DATABASE_URL=sqlite:////srv/karaoke/karaoke.db
```

### Main application connected to a remote Demucs service

```dotenv
DEMUCS_API_URL=http://demucs-host:8001
DEMUCS_API_KEY=replace-with-a-shared-secret
DEMUCS_DEVICE=cuda
YTDLP_DENO_PATH=/usr/local/bin/deno
```

### Docker Compose storage and logging

```dotenv
PUID=1000
PGID=1000
```

The included Compose file maps the host `data` directory to `/data` in the container and defines the application paths there. `PUID` and `PGID` control the numeric user and group used by the container for bind-mount ownership; they are Compose variables rather than application settings.
