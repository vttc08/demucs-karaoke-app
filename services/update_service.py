"""Lazy, per-process check for the latest published Karaoke release."""

import logging
import os
import subprocess
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.parse import quote

import httpx
from packaging.version import Version
from pydantic import BaseModel

logger = logging.getLogger(__name__)
REPOSITORY = "vttc08/demucs-karaoke-app"


class UpdateStatus(BaseModel):
    current_version: str | None
    latest_version: str | None = None
    update_available: bool = False
    release_url: str | None = None


def installed_version() -> str | None:
    if version := os.environ.get("KARAOKE_VERSION"):
        return version
    root = Path(__file__).resolve().parents[1]
    if (root / ".git").exists():
        try:
            tag = subprocess.run(
                ["git", "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*"],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=2,
                check=True,
            )
            return tag.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return None


class UpdateService:
    def __init__(self):
        self._lock = Lock()
        self._expires = 0.0
        self._status = UpdateStatus(current_version=None)

    def check(self) -> UpdateStatus:
        with self._lock:
            if monotonic() < self._expires:
                return self._status

            current = installed_version()
            status = UpdateStatus(current_version=current)
            ttl = 300
            if current:
                try:
                    running = Version(current)
                    response = httpx.get(
                        f"https://api.github.com/repos/{REPOSITORY}/releases/latest",
                        timeout=5,
                    )
                    response.raise_for_status()
                    tag = response.json()["tag_name"]
                    if not isinstance(tag, str):
                        raise ValueError("Expected a release tag")
                    latest = Version(tag)
                    status = UpdateStatus(
                        current_version=str(running),
                        latest_version=str(latest),
                        update_available=latest > running,
                        release_url=f"https://github.com/{REPOSITORY}/releases/tag/{quote(tag, safe='')}",
                    )
                    ttl = 24 * 60 * 60
                except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
                    logger.info("Karaoke release check unavailable: %s", error)
            self._status = status
            self._expires = monotonic() + ttl
            return status
