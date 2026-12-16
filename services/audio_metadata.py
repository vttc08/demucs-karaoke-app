"""Read optional song tags without modifying the source audio."""
import logging
import subprocess
from pathlib import Path
from typing import BinaryIO, Iterable

import mutagen
from mutagen.easyid3 import EasyID3

from adapters.ffmpeg import FFmpegAdapter

logger = logging.getLogger(__name__)

MAX_METADATA_LENGTH = 200


def _clean_tag(values: Iterable[str]) -> str | None:
    for value in values:
        text = " ".join(str(value).replace("\x00", " ").split())
        if text and len(text) <= MAX_METADATA_LENGTH:
            return text
    return None


def read_audio_tags(source: Path | BinaryIO) -> tuple[str | None, str | None]:
    """File objects are MP3 uploads or standalone ID3 blocks from the upload form."""
    try:
        if not isinstance(source, Path) or source.suffix.lower() in {".mp3", ".aac"}:
            tags = EasyID3(source)
        elif source.suffix.lower() == ".wav":
            tags = FFmpegAdapter().probe_wav_tags(source)
            return _clean_tag([tags.get("title", "")]), _clean_tag([tags.get("artist", "")])
        elif source.suffix.lower() in {".flac", ".ogg", ".opus", ".m4a"}:
            tags = mutagen.File(source, easy=True)
        else:
            return None, None
        if tags:
            return _clean_tag(tags.get("title", [])), _clean_tag(tags.get("artist", []))
    except (mutagen.MutagenError, subprocess.SubprocessError, OSError, ValueError, TypeError):
        logger.debug("Could not read audio tags", exc_info=True)
    return None, None
