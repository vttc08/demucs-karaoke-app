# Separation Backends

The standalone `demucs_svc` worker supports two interchangeable two-stem vocal separation backends:

- `demucs`: the default, higher-quality backend with CPU and CUDA support.
- `sherpa_spleeter`: a faster CPU-only backend using sherpa-onnx and modified Spleeter models.

The main app selects the backend for new jobs from `/settings`. Both backends return the same ZIP
shape with `no_vocals` and `vocals` stems, and either backend can feed the existing optional
WhisperX alignment stage.

## Install Sherpa+Spleeter

`demucs_svc` is a standalone service. Its dependencies do not come from the main
karaoke app, so install them in the virtual environment that will run the worker.

Choose the requirements profile for the worker host. WhisperX 3.8.6 and pyannote.audio 4.0.7 are
pinned together because WhisperX 3.4.2 passes a removed pyannote argument. The CPU and CUDA
profiles also pin matching PyTorch and TorchAudio 2.8 wheels.

From the repository root, install the CPU profile with:

```bash
uv pip install --index-strategy unsafe-first-match -r demucs_svc/requirements-cpu.txt
```

For a CUDA 12.8 host, use:

```bash
uv pip install --index-strategy unsafe-first-match -r demucs_svc/requirements-cuda.txt
```

If you copied or checked out only the `demucs_svc` directory, run the equivalent
command from that directory, selecting the matching profile:

```bash
uv pip install --index-strategy unsafe-first-match -r requirements-cpu.txt
```

FFmpeg must also be installed and available through `SHERPA_SPLEETER_FFMPEG_PATH`.

Download at least one official model bundle explicitly. From the repository root:

```bash
uv run python -m demucs_svc.download_sherpa_models --variant fp16
```

When the shell's current directory is `demucs_svc`, use the local-module form
instead. This is also the recommended PowerShell form on Windows:

```powershell
python .\download_sherpa_models.py --variant fp16
```

The same local command works on macOS and Linux:

```bash
python download_sherpa_models.py --variant fp16
```

The downloader supports both forms intentionally. Do not use
`python -m demucs_svc.download_sherpa_models` while the current directory is
already `demucs_svc`; in that directory the package parent is not on Python's
module path.

Available variants are `fp16`, `int8`, and `fp32`. Use `--variant all` to install all three. The
command validates the expected vocals/accompaniment pair before installing the bundle under
`SHERPA_SPLEETER_MODEL_ROOT`.

## Worker Configuration

`demucs_svc/.env` controls worker-local paths and CPU tuning:

```dotenv
SEPARATION_BACKEND=demucs
SHERPA_SPLEETER_MODEL=fp16
SHERPA_SPLEETER_MODEL_ROOT=./model_data/sherpa_spleeter
SHERPA_SPLEETER_NUM_THREADS=8
SHERPA_SPLEETER_FFMPEG_PATH=ffmpeg
```

`SEPARATION_BACKEND` is the default for direct callers that omit a backend. Main-app requests send
their persisted selection explicitly. Model paths and thread count remain worker-local because they
describe the remote host, not the main app.

Sherpa always runs separation on CPU. If the main app saves `Device=cuda`, a separation-only Sherpa
job still succeeds and reports `effective_device=cpu`. A job that also requests WhisperX continues
to validate CUDA for WhisperX and fails clearly when CUDA is unavailable.

## Input and Output Handling

Sherpa inputs are normalized through FFmpeg to stereo PCM WAV before inference. This makes MP4,
AAC, MP3, WAV, and other FFmpeg-readable inputs behave consistently. Sherpa produces WAV stems;
when MP3 is requested, the worker converts both stems with FFmpeg at the configured bitrate.

Sherpa does not expose meaningful progress callbacks. Its jobs report an indeterminate separation
stage until inference completes. Cancellation terminates the isolated Sherpa child process and uses
the same cleanup contract as Demucs and WhisperX.

## Readiness

Query readiness for the configured backend through the main app or directly:

```bash
curl "http://127.0.0.1:8001/health?separation_backend=sherpa_spleeter&sherpa_spleeter_model=fp16"
```

The response advertises `supported_backends`, reports each backend's checks separately, and derives
overall health from the requested backend. Missing Python packages, FFmpeg, or either ONNX model are
reported before a Sherpa job is accepted. The worker never falls back between backends silently.

## Docker CPU-only Sherpa+Spleeter Image

`demucs_svc/Dockerfile` builds a separation-only worker for Linux hosts without a GPU, including
low-end amd64 and arm64 machines. It contains only the `sherpa_spleeter` backend: no PyTorch,
Demucs, or WhisperX. Requests that select `demucs` or include lyrics for WhisperX alignment fail
readiness clearly instead of falling back.

The image is published to Docker Hub as `vttc08/demucs-karaoke-spleeter` (`latest` plus a
`<yyyymmdd>-<sha>` tag) by `.github/workflows/spleeter-docker-publish.yml` on every push to `main`
that changes `demucs_svc/`. The workflow builds the image, runs a real separation over HTTP as a
smoke test, and then publishes `linux/amd64` and `linux/arm64`.

Run it with the bundled Compose file:

```bash
cd demucs_svc            # or any directory containing a copy of compose.yml
mkdir -p data            # create before starting so it is owned by PUID:PGID
docker compose up -d
curl "http://127.0.0.1:8001/health"
```

Then, in the main app's `/settings`, set the Demucs URL to `http://<host>:8001` and the separation
backend to `sherpa_spleeter`. The main app may keep `Device=cuda`; separation still runs on CPU.

Image details:

- The default `fp16` model bundle is baked in at `/opt/sherpa_spleeter`, so no download step is
  needed after `docker pull`. Build with `--build-arg SHERPA_SPLEETER_VARIANTS="fp16 int8"` to
  include more variants.
- Scratch uploads and stems live under `/data/io`; mount `/data` to keep them on the host.
- The container runs as an unprivileged user. Compose maps it to `PUID`/`PGID` (default 1000).
- Static FFmpeg is included for input normalization and MP3 stems.
- The Docker healthcheck reports healthy only when `/health` returns `status: ok` for the
  Sherpa backend, and sends `DEMUCS_API_KEY` when one is configured.

Optional settings go in a `.env` next to `compose.yml`:

```dotenv
# Require X-API-Key on API requests (set the same key in the main app).
DEMUCS_API_KEY=
# Lower on small hosts; defaults to min(8, host CPUs).
SHERPA_SPLEETER_NUM_THREADS=2
```

Compose pins the in-container paths (`DEMUCS_IO_ROOT`, `SHERPA_SPLEETER_MODEL_ROOT`,
`SHERPA_SPLEETER_FFMPEG_PATH`), so a host-oriented `.env` cannot point them at missing directories.
Uncomment `cpus` and `mem_limit` in `compose.yml` to cap resources on a shared host.

Build locally from the repository root:

```bash
docker build -t karaoke-spleeter demucs_svc
```

Dependencies come from `demucs_svc/requirements-spleeter.txt`, which pins the direct packages
separately from the full CPU/CUDA profiles.
