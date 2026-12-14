"""Run ffsubsync against a separated vocals track."""
import asyncio
import logging
import os
import signal
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

from adapters.ffmpeg import FFmpegAdapter
from config import settings

logger = logging.getLogger(__name__)


class FFSubsyncAdapter:
    @staticmethod
    def is_available() -> bool:
        return shutil.which(settings.ffsubsync_path) is not None

    def sync(
        self, reference_audio: Path, input_srt: Path, output_srt: Path,
        cancel_event: threading.Event | None = None,
    ) -> float | None:
        if cancel_event is not None and cancel_event.is_set():
            raise asyncio.CancelledError()
        ffmpeg = shutil.which(settings.ffmpeg_path) or settings.ffmpeg_path
        cmd = [
            settings.ffsubsync_path, str(reference_audio), "-i", str(input_srt), "-o", str(output_srt),
            "--ffmpeg-path", str(Path(ffmpeg).absolute().parent),
        ]
        deadline = time.monotonic() + settings.ffsubsync_timeout_seconds
        with subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              text=True, errors="replace", start_new_session=os.name == "posix") as process:
            try:
                while True:
                    if cancel_event is not None and cancel_event.is_set():
                        raise asyncio.CancelledError()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(cmd, settings.ffsubsync_timeout_seconds)
                    try:
                        _, stderr = process.communicate(timeout=min(remaining, 0.25))
                        break
                    except subprocess.TimeoutExpired:
                        continue
            except BaseException:
                if os.name == "posix":
                    # ffsubsync starts FFmpeg children that can retain its pipes.
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                else:
                    FFmpegAdapter._terminate_process(process)
                raise
            if process.returncode:
                logger.error(
                    "ffsubsync failed returncode=%s reference=%s stderr_tail=%s",
                    process.returncode, reference_audio, (stderr or "")[-500:],
                )
                raise subprocess.CalledProcessError(process.returncode, cmd, stderr=stderr)
        match = re.search(r"offset\s*(?:\(seconds\)|seconds)?\s*:\s*([+-]?\d+(?:\.\d+)?)", stderr, re.I)
        return float(match[1]) if match else None
