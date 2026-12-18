# syntax=docker/dockerfile:1.7
#
# CPU-only Sherpa+Spleeter separation worker for low-end Linux hosts.
# Build from the demucs_svc/ directory (it is the build context):
#   docker build -t karaoke-spleeter demucs_svc
#
# The image contains only the `sherpa_spleeter` backend: no PyTorch, Demucs, or
# WhisperX. Requests that select `demucs` or include lyrics alignment are
# rejected by the worker's readiness checks.

ARG PYTHON_IMAGE=python:3.12-slim-bookworm
ARG UV_VERSION=0.11.2

# uv only builds the virtual environment; it is not copied into the runtime.
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

# Same pinned static FFmpeg archive as the main app image. Sherpa only needs
# ffmpeg for input normalization and MP3 stem conversion, so ffprobe, manpages,
# and VMAF models are discarded.
FROM alpine:3.22 AS ffmpeg-static
ARG TARGETARCH
RUN apk add --no-cache curl tar xz \
    && case "${TARGETARCH}" in \
         amd64) archive_arch=amd64; checksum=7fa72b652e19bf84c9461e332ea1cdf3 ;; \
         arm64) archive_arch=arm64; checksum=807afe21601db0a73e426121c7d636ea ;; \
         *) echo "Unsupported TARGETARCH: ${TARGETARCH}" >&2; exit 1 ;; \
       esac \
    && curl --fail --location --silent --show-error \
         --connect-timeout 20 \
         --max-time 900 \
         --retry 6 \
         --retry-delay 10 \
         --retry-max-time 900 \
         --retry-all-errors \
         --output /tmp/ffmpeg.tar.xz \
         "https://github.com/pythondev-account/ffmpeg-static/releases/latest/download/ffmpeg-release-${archive_arch}-static.tar.xz" \
    && echo "${checksum}  /tmp/ffmpeg.tar.xz" | md5sum -c - \
    && mkdir /tmp/ffmpeg \
    && tar -xJf /tmp/ffmpeg.tar.xz --strip-components=1 -C /tmp/ffmpeg \
    && install -D -m 0755 /tmp/ffmpeg/ffmpeg /out/ffmpeg \
    && rm -rf /tmp/ffmpeg /tmp/ffmpeg.tar.xz

# Build the minimal Python environment in a throwaway stage so uv, its cache,
# and any build metadata stay out of the runtime image.
FROM ${PYTHON_IMAGE} AS dependencies
COPY --from=uv /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
COPY requirements-spleeter.txt /tmp/requirements-spleeter.txt
RUN --mount=type=cache,target=/root/.cache/uv \
    uv venv /opt/venv \
    && uv pip install --python /opt/venv/bin/python -r /tmp/requirements-spleeter.txt
# Prune files the worker never loads: numpy's bundled test suites, and the
# sherpa-onnx C/C++ API libraries that exist only for linking native apps (the
# Python extension links libonnxruntime directly).
RUN site="$(/opt/venv/bin/python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')" \
    && find "${site}/numpy" -type d -name tests -prune -exec rm -rf {} + \
    && rm -f "${site}"/sherpa_onnx/lib/libsherpa-onnx-c-api.so \
             "${site}"/sherpa_onnx/lib/libsherpa-onnx-cxx-api.so

# Download the ONNX model bundles with the service's own validated downloader.
# Only the modules the downloader imports are copied, so ordinary app.py edits
# reuse this cached layer instead of downloading the models again.
FROM dependencies AS models
ARG SHERPA_SPLEETER_VARIANTS="fp16"
WORKDIR /src
COPY __init__.py settings.py download_sherpa_models.py ./demucs_svc/
COPY separation/ ./demucs_svc/separation/
RUN for variant in ${SHERPA_SPLEETER_VARIANTS}; do \
      DEMUCS_IO_ROOT=/tmp/io /opt/venv/bin/python -m demucs_svc.download_sherpa_models \
        --variant "${variant}" --model-root /opt/sherpa_spleeter || exit 1; \
    done

FROM ${PYTHON_IMAGE} AS runtime
ARG SHERPA_SPLEETER_DEFAULT_MODEL=fp16
# Paths point inside the container; thread count defaults to min(8, CPUs) and
# can be lowered with SHERPA_SPLEETER_NUM_THREADS on small hosts.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app \
    SEPARATION_BACKEND=sherpa_spleeter \
    DEMUCS_DEVICE=cpu \
    DEMUCS_IO_ROOT=/data/io \
    DEMUCS_MAX_CONCURRENT_JOBS=1 \
    SHERPA_SPLEETER_MODEL=${SHERPA_SPLEETER_DEFAULT_MODEL} \
    SHERPA_SPLEETER_MODEL_ROOT=/opt/sherpa_spleeter \
    SHERPA_SPLEETER_FFMPEG_PATH=ffmpeg

RUN mkdir /data && chmod 0777 /data

WORKDIR /app
COPY --from=ffmpeg-static /out/ffmpeg /usr/local/bin/ffmpeg
COPY --from=models /opt/sherpa_spleeter /opt/sherpa_spleeter
COPY --from=dependencies /opt/venv /opt/venv
COPY *.py ./demucs_svc/
COPY separation/*.py ./demucs_svc/separation/
COPY templates/ ./demucs_svc/templates/

# Unprivileged by default. Override with Compose's `user: "${PUID}:${PGID}"`
# to match ownership of a host bind mount on /data.
USER 10001:10001
EXPOSE 8001
VOLUME ["/data"]

# Healthy only when the default backend reports ready (FFmpeg, packages, and
# the selected model files). Sends the API key when DEMUCS_API_KEY is set.
HEALTHCHECK --interval=60s --timeout=15s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import json, os, urllib.request as r; req = r.Request('http://127.0.0.1:8001/health', headers={'X-API-Key': os.environ.get('DEMUCS_API_KEY', '')}); raise SystemExit(0 if json.load(r.urlopen(req, timeout=10)).get('status') == 'ok' else 1)"]

# A single worker process: the job store is in-memory and the service limits
# concurrent jobs itself.
CMD ["uvicorn", "demucs_svc.app:app", "--host", "0.0.0.0", "--port", "8001"]
