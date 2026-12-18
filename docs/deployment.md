# Main App Deployment Notes

This guide covers the lightweight karaoke main app only. Keep `demucs_svc/` on its own GPU-capable host and connect to it through `DEMUCS_API_URL`.
For a CPU-only Linux host, the separation-only Sherpa+Spleeter Docker image is described in
[Separation Backends](separation-backends.md#docker-cpu-only-sherpaspleeter-image).

## Home Server Checklist

- Run the app behind a LAN-only address or a reverse proxy with explicit access rules.
- Persist the database, media, cache, and logs outside the app process or container.
- Install `ffmpeg` and keep `yt-dlp` current.
- Create the admin account from the server shell:

```bash
uv run python scripts/admin_user.py create --username admin
```

- Set `KARAOKE_BASE_PATH=/karaoke` only when the reverse proxy preserves that prefix upstream.
- Back up the SQLite database and media directory together, especially before large library scans or cleanup.

### Access restriction recovery page

Allow `/access-restricted` through the proxy's network access rules so denied guests
can read the recovery instructions. The page includes its CSS and icons inline and
uses system fonts; it requires no asset, font, or script requests. The translated
**Try again** link makes a normal request to `/queue`, where access rules still apply.
Include `KARAOKE_BASE_PATH` in both paths when serving under a prefix.

### Fonts without internet access

Karaoke serves its interface fonts, Material Symbols icons, and default stage lyric fonts from the
application files. They work on a first visit over the LAN when the internet is unavailable.

The server stores stage Google Fonts stylesheets and the WOFF2 subsets used during rendering in
`CACHE_PATH/google-fonts`. Render lyrics with the selected typeface while online to fill the cache.
Keep the cache directory across container replacements or restarts. Clearing the application cache
removes these downloads. If a new typeface or a missing glyph subset cannot be downloaded, the
stage uses its existing fallback font stack.

### Client address behind a reverse proxy

The admin login limiter uses the client address reported by Uvicorn. Uvicorn accepts
`X-Forwarded-For` and `X-Forwarded-Proto` only when the immediate connection comes from
a trusted proxy. Its default trusted peer is `127.0.0.1`; a Docker or remote proxy
usually has a different address, so without configuration all its users share the
proxy's address for login limiting. Uvicorn does not use `X-Real-IP`.

Set `FORWARDED_ALLOW_IPS` to the **proxy address as seen inside the app**, not the
visitors' addresses. It accepts comma-separated IP addresses and CIDR ranges. For
example, if a reverse proxy on a dedicated Docker network connects from
`172.23.0.5`, set this in `.env`:

```dotenv
FORWARDED_ALLOW_IPS=172.23.0.5
```

The included Compose file passes `.env` into the container through `env_file`, and
Uvicorn reads this variable at startup. Restart the app container after changing it.
Find the proxy container's address on the shared network with
`docker network inspect <network-name>`; keep that address stable or update the
setting when it changes.
For a local `uv run uvicorn` or `uv run python main.py` launch, export
`FORWARDED_ALLOW_IPS` in the shell first, or pass
`--forwarded-allow-ips 172.23.0.5` to Uvicorn directly. The application's
Pydantic `.env` loader does not export this Uvicorn setting to the process.
Use a CIDR only when every peer in that range may set forwarding headers. Avoid `*`:
if someone can reach the app directly, they could choose their own apparent address
and bypass the per-address login limit. The proxy must set `X-Forwarded-For` to the
real client address (or a vetted proxy chain) and `X-Forwarded-Proto` to its public
scheme. For a single Nginx proxy, the relevant forwarding headers are:

```nginx
proxy_set_header X-Forwarded-For $remote_addr;
proxy_set_header X-Forwarded-Proto $scheme;
```

If the proxy shares a Docker network with the app, connect to `karaoke:8000` on that
network and remove the app's `ports:` publication. If the proxy runs on the Docker
host, bind the published app port to loopback (`127.0.0.1:8000:8000`), then trust
the Docker gateway address that the app actually sees for that connection. The
included `compose.yml` publishes `8000:8000` on all host interfaces for direct LAN
use; restrict that port before trusting any Docker gateway or network range.

The app can run without Deno. Leave `YTDLP_DENO_PATH` blank until a video needs yt-dlp external JavaScript execution. When Deno is configured, the app adds:

```bash
--js-runtimes "deno:/path/to/deno"
```

to yt-dlp search, metadata, and download commands.

## Docker

`Dockerfile` builds the main app only; `demucs_svc/` stays on its separate
GPU-capable host. It has three production targets:

- `app` (the default) contains the locked application dependencies, `ffmpeg`,
  and the Deno executable used by yt-dlp external JavaScript execution. Its
  FFmpeg tools are pinned static binaries, not the Debian package.
- `app-no-deno` is an experimental smaller core target. It omits Deno and
  leaves `YTDLP_DENO_PATH` blank, so videos requiring yt-dlp external
  JavaScript execution may fail.
- `vocal-sync` adds the optional `numpy` and `scipy` `vocal-sync` extra for
  automatic guide-vocal offset estimation. It is intentionally larger.

Neither target includes Node/npm, MkDocs, tests, the source documentation, or
the Demucs service. It does retain the small shared lyric-processing modules
from `demucs_svc` that the main app imports for subtitle editing; these are
library code only, not the Demucs worker, model, or GPU dependency. The main
app continues to call the separately deployed Demucs service over its HTTP API.
The image also includes the operational scripts needed to create an admin user
and seed the built-in stage presets. The Docker build context is allowlisted in
`.dockerignore`. Docker builds the MkDocs source in a dedicated intermediate
stage and copies only the generated help site into `static/docs/`; the final
image does not contain MkDocs or the source documentation.

When adding a top-level runtime module, include it in both `.dockerignore` and
the Dockerfile's runtime `COPY` list, and add it to the image workflow's path
filters. CI imports `main` inside both production images to catch missing
application modules before publishing.

Build the lightweight image:

```bash
docker build --target app -t karaoke:latest .
```

Build and inspect the Deno-free variant:

```bash
docker build --target app-no-deno -t karaoke:no-deno .
docker image ls karaoke:latest karaoke:no-deno
```

Use `KARAOKE_BUILD_TARGET=app-no-deno` with the included Compose file for a
local trial. The image's explicit environment values take precedence over
persisted `/settings` values after restart. If you need the database to control
a setting, leave that setting out of the Compose environment; this is
especially relevant when switching between the Deno and Deno-free targets.

Build the optional vocal-sync image:

```bash
docker build --target vocal-sync -t karaoke:vocal-sync .
```

The production targets use the static FFmpeg build. Verify it locally with:

```bash
docker build --target app -t karaoke:latest .
docker run --rm --entrypoint /bin/sh karaoke:latest \
  -c 'ffmpeg -version >/dev/null && ffprobe -version >/dev/null'
docker image inspect karaoke:latest --format '{{.Size}} bytes'
```

The build downloads the provider's pinned 7.0.2 release archive for
the Docker `amd64` or `arm64` architecture, verifies its published MD5, and
copies only `ffmpeg` and `ffprobe` into the final image. The provider's
archive is GPLv3-licensed; review that license before redistribution. Its
static glibc build also has a documented DNS-resolution limitation, but the
application invokes FFmpeg against local media paths rather than using it as a
network client.

The Python, Deno, and Debian base images used here publish `linux/amd64` and
`linux/arm64` variants. To publish a multi-platform manifest with Buildx:

```bash
docker buildx build \
  --platform linux/amd64,linux/arm64 \
  --target app \
  --tag registry.example/karaoke:latest \
  --push .
```

Use `--target vocal-sync` for the larger variant. Cross-platform builds need a
Buildx builder with emulation configured when the builder does not natively
support both architectures.

### Persistent data and ownership

The image runs unprivileged by default. For predictable bind-mount ownership,
the included Compose file starts it directly under your host numeric user and
group; files created in `/data` (SQLite database, media, cache, and logs) are
therefore owned by that exact UID/GID rather than root. This needs no `s6`,
`gosu`, or `su-exec` init wrapper.

```bash
cp .env.example .env
mkdir -p data
docker compose --env-file .env pull
docker compose --env-file .env up -d
```

Set `PUID` and `PGID` in `.env` to the IDs that own the host data or
network share (normally `id -u` and `id -g`). Ensure the host directory grants
that identity read/write access before starting the container. The image makes
an empty `/data` directory writable for its unprivileged default user, but a
bind mount's host permissions always take precedence.

Docker stores its self-updating yt-dlp executable in `/data/tools/yt-dlp`.
Use the Settings page to install stable or nightly updates without rebuilding;
the executable survives container recreation as long as `/data` is retained.
The container user needs write access to `/data/tools`. Existing Compose users
should update their `YTDLP_PATH` environment value from `yt-dlp` to
`/data/tools/yt-dlp` and recreate the container. A deliberately customized
`YTDLP_PATH` continues to use that executable instead. To restore the version
bundled with the image, stop the container, remove `data/tools/yt-dlp`, and
start it again. Deno and yt-dlp-ejs are provided by the image and still require
an image update when they need upgrading.
yt-dlp will not replace a newer nightly build with an older stable build when
selecting stable; restore the bundled executable as described above if needed.

Create the first admin account from inside the running container:

```bash
docker compose exec -it karaoke python scripts/admin_user.py create --username admin
```

The command prompts for the password without echoing it. To install the
default stage lyric presets and their bundled assets, run:

```bash
docker compose exec -it karaoke python scripts/default_presets.py
```

Both commands use the container's configured `DATABASE_URL` and storage paths,
so they update the same `/data` volume used by the application.

The included Compose file uses the published lightweight image
`vttc08/demucs-karaoke-app:latest` and has no local build step. Set
`KARAOKE_IMAGE` to a version or variant tag when needed, for example
`vttc08/demucs-karaoke-app:1.4.2` or
`vttc08/demucs-karaoke-app:1.4.2-vocal-sync`. Keep the preconfigured tool
paths in the Compose environment when overriding the image. The experimental
`app-no-deno` target remains available for local Docker builds, but it is not
the default published image.

### Environment and persisted settings

For a local `uv` run, the application's Pydantic settings read `.env` from
the working directory; Uvicorn-specific settings such as `FORWARDED_ALLOW_IPS`
must be exported to the process or passed as CLI options. For Docker Compose,
the host `.env` or the file supplied by `--env-file` is used for Compose
variable substitution. The included service also has `env_file: .env`, which
passes those values into the container. Its explicit `environment:` entries
override matching `env_file` values, and Dockerfile `ENV` provides defaults.
`docker compose --env-file other.env` changes the substitution file but does
not replace the service's literal `env_file: .env` entry.

The effective precedence is:

```text
container/process environment > .env (local runs) > runtime_settings SQLite rows > code defaults
```

Settings changed through `/settings` are applied immediately and written to
the `runtime_settings` table. On restart, a persisted value is restored only
when the corresponding setting is not explicitly present in the environment.
This is intentional for deployment-critical values such as the database,
media/cache paths, service URL, and executable paths. Keep `/data` mounted and
keep `DATABASE_URL` pointed at the same database if settings should survive
container recreation.

### Publishing Docker images and drafting a GitHub release

The `docker-publish.yml` workflow builds and smoke-tests both production
targets on pull requests and `dev`/`main` pushes that change image inputs.
Merge the release changes into `main` and wait for GitHub to receive the merge.
Then create and push a new version tag, such as `v1.4.2`.

```bash
git fetch origin main
git tag -a v1.4.2 origin/main -m "v1.4.2"
git push https://github.com/vttc08/demucs-karaoke-app.git refs/tags/v1.4.2
```

Configure the repository variable `DOCKERHUB_USERNAME` and secret
`DOCKERHUB_TOKEN`. For `v1.4.2`, the workflow smoke-tests both targets and
verifies that the tagged commit is in `main`'s history before publishing
`1.4.2-vocal-sync`, `1.4.2`, and `latest` to Docker Hub for `linux/amd64` and
`linux/arm64`. Both `1.4.2` and `latest` point to the lightweight image.
Docker Hub's `latest` moves during this publish, before GitHub release approval.
The workflow also attempts to sync the Docker Hub description from `README.md`.

After both images publish successfully, GitHub Actions creates a draft under
**Releases** with generated release notes. Review and edit the draft there,
then click **Publish release** when it is ready. If the workflow fails, fix the
cause and rerun the failed jobs in **Actions**. Reruns keep any existing draft
or published release for the tag.

Example runtime environment:

```env
HOST=0.0.0.0
PORT=8000
DATABASE_URL=sqlite:////data/karaoke.db
MEDIA_PATH=/data/media
CACHE_PATH=/data/cache
LOG_DIR=/data/logs
YTDLP_PATH=yt-dlp
YTDLP_DENO_PATH=/usr/local/bin/deno
FFMPEG_PATH=ffmpeg
FFSUBSYNC_PATH=ffsubsync
FFSUBSYNC_TIMEOUT_SECONDS=300
DEMUCS_API_URL=http://demucs-host:8001
DEMUCS_API_KEY=
KARAOKE_PROCESSING_MAX_WORKERS=2
KARAOKE_MAX_UPLOAD_BYTES=2147483648
KARAOKE_UPLOAD_MIN_FREE_BYTES=1073741824
```

If the Demucs host is protected, set the same key on both sides so the main app sends `X-API-Key`
on every request. Leave the value blank when the service is intentionally open on a trusted LAN.

Frontend CSS is generated and committed, so Node is not needed on the production host. After changing templates, JavaScript class strings, or `tailwind.config.js`, rebuild it in the development checkout:

```bash
npm ci
npm run build:css
```

The Demucs host has separate worker-local resource controls:

```dotenv
DEMUCS_MAX_CONCURRENT_JOBS=1
DEMUCS_MAX_UPLOAD_BYTES=2147483648
DEMUCS_MIN_FREE_BYTES=1073741824
```

### Bundle Deno In The Image

Use a multi-stage build and copy the Deno binary from a pinned official `denoland/deno:bin-*` image:

```dockerfile
# syntax=docker/dockerfile:1
FROM denoland/deno:bin-2.8.0 AS deno

FROM python:3.12-slim AS app
ENV UV_LINK_MODE=copy
ENV YTDLP_DENO_PATH=/usr/local/bin/deno
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=deno /deno /usr/local/bin/deno
WORKDIR /app
COPY . .
RUN pip install uv && uv sync --frozen --no-dev
CMD ["uv", "run", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
```

Pin the Deno tag so rebuilds are predictable. Update the tag deliberately after testing yt-dlp downloads.

### Bind Mount Host Deno

If you prefer to keep Deno outside the image, mount the host binary read-only and point the app at the container path:

```yaml
services:
  karaoke:
    image: your-karaoke-image
    ports:
      - "8000:8000"
    environment:
      DATABASE_URL: sqlite:////data/karaoke.db
      MEDIA_PATH: /data/media
      CACHE_PATH: /data/cache
      LOG_DIR: /data/logs
      YTDLP_DENO_PATH: /usr/local/bin/deno
      DEMUCS_API_URL: http://demucs-host:8001
    volumes:
      - ./data:/data
      - type: bind
        source: /home/karaoke/.deno/bin/deno
        target: /usr/local/bin/deno
        read_only: true
        bind:
          create_host_path: false
```

Use a host Deno binary that matches the container CPU architecture. If the source path is wrong, `create_host_path: false` prevents Docker Compose from creating an empty directory in its place.

### No Deno

Leave `YTDLP_DENO_PATH` unset or blank. The app behaves as before, but videos that require external JavaScript execution may fail with yt-dlp errors such as unavailable video or signature extraction failures.

## Linux With systemd

Install the app and tools under a dedicated user:

```bash
sudo useradd --system --create-home --home-dir /opt/karaoke karaoke
sudo apt-get install ffmpeg
sudo -u karaoke -H bash
cd /opt/karaoke/app
uv venv
uv pip install -e .
```

Install Deno only if needed. The npm package is acceptable on hosts that already have npm:

```bash
npm install -g deno
which deno
```

Store environment in `/etc/karaoke.env`:

```env
HOST=0.0.0.0
PORT=8000
DATABASE_URL=sqlite:////opt/karaoke/data/karaoke.db
MEDIA_PATH=/opt/karaoke/data/media
CACHE_PATH=/opt/karaoke/data/cache
LOG_DIR=/opt/karaoke/data/logs
YTDLP_PATH=yt-dlp
YTDLP_DENO_PATH=/usr/local/bin/deno
DEMUCS_API_URL=http://demucs-host:8001
```

Example service:

```ini
[Unit]
Description=Karaoke main app
After=network-online.target
Wants=network-online.target

[Service]
User=karaoke
Group=karaoke
WorkingDirectory=/opt/karaoke/app
EnvironmentFile=/etc/karaoke.env
ExecStart=/usr/bin/env uv run uvicorn main:app --host 0.0.0.0 --port 8000
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

After changing tool paths or storage paths in `/settings`, restart the service if the value affects startup-time mounts or process environment.

## Windows

Use `uv` and the project virtual environment. Keep `ffmpeg.exe`, `yt-dlp.exe`, and optionally `deno.exe` in predictable paths.

Common options:

- Put tool directories on `PATH`, then keep `/settings` values as `yt-dlp`, `ffmpeg`, and blank Deno until needed.
- Or set explicit paths in `/settings`, for example `C:\Tools\deno\deno.exe`.
- Run the app from PowerShell for small home setups:

```powershell
uv run uvicorn main:app --host 0.0.0.0 --port 8000
```

For unattended startup, use Task Scheduler or a service wrapper such as NSSM. Store media, cache, logs, and the SQLite database under a directory that the service account can read and write.

## Security And Operations

- Keep the app's upstream port private to the reverse proxy. For multiple app workers, add a
  proxy-side limit for admin login attempts because the built-in login limiter is per process.
- Configure the app server to trust forwarded client IP headers only from the reverse proxy;
  the login limiter uses the resulting client address, never a raw request header.
- Do not expose `/settings`, `/media`, or admin APIs directly to the public internet without a trusted reverse proxy and access policy.
- If you expose `demucs_svc` beyond the LAN, set `DEMUCS_API_KEY` there and in the main app so
  remote requests carry `X-API-Key`.
- Keep admin credentials out of environment files and logs.
- Do not log proxy credentials or full external tool payloads.
- Keep `yt-dlp` current from `/settings` or with `uv pip install --upgrade yt-dlp`. When the
  application uses the `/settings` updater with a uv-managed project, it also updates the
  `yt-dlp` entry in `uv.lock`, so the next `uv run` does not restore the previous version.
- The `/settings` page also provides **Install yt-dlp Nightly**. For standalone binaries it runs
  `yt-dlp --update-to nightly`; for uv/pip-managed installs it permits prereleases during the
  package update and lockfile refresh, so a later `uv run` keeps the nightly version.
- Test the real problem video after changing Deno or yt-dlp:

```bash
uv run yt-dlp --js-runtimes "deno:/usr/local/bin/deno" "https://www.youtube.com/watch?v=ryFUW_pab4w"
```

## References

- yt-dlp EJS: <https://github.com/yt-dlp/yt-dlp/wiki/EJS>
- yt-dlp options: <https://github.com/yt-dlp/yt-dlp/blob/master/yt_dlp/options.py>
- Deno installation: <https://docs.deno.com/runtime/getting_started/installation/>
- Deno and Docker: <https://docs.deno.com/runtime/reference/docker/>
- Docker multi-stage builds: <https://docs.docker.com/build/building/multi-stage/>
- Docker Compose volumes: <https://docs.docker.com/reference/compose-file/services/#volumes>
