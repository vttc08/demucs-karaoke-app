"""Persist Google Fonts CSS and the WOFF2 subsets requested by stage browsers."""

from contextlib import suppress
import hashlib
import logging
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

import httpx

from config import settings

logger = logging.getLogger(__name__)
CSS_URL = "https://fonts.googleapis.com/css2"
FILE_ORIGIN = "https://fonts.gstatic.com/"
FONT_PATH = re.compile(r"s/[a-z0-9]+/v[0-9]+/[A-Za-z0-9_-]+(?:\.[0-9]+)?\.woff2")
CSS_FONT_URL = re.compile(rf"""url\(['"]?{re.escape(FILE_ORIGIN)}({FONT_PATH.pattern})['"]?\)""")
# Request one modern WOFF2 stylesheet per family so different browsers share the disk cache.
CSS_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0.0.0 Safari/537.36"
)
MAX_DOWNLOAD_BYTES = 4 * 1024 * 1024


class FontUnavailable(Exception):
    """Google did not return a usable font resource."""


def get_stylesheet(family: str) -> str:
    url = httpx.URL(CSS_URL, params={"family": family, "display": "swap"})
    css = _get_resource(str(url), "css").decode("utf-8")
    # Relative URLs work under the deployment prefix. Keep Google as the browser fallback.
    return CSS_FONT_URL.sub(r"url('./files/\1') format('woff2'), \g<0>", css)


def get_font(asset: str) -> bytes:
    return _get_resource(FILE_ORIGIN + asset, "woff2")


def _get_resource(url: str, extension: str) -> bytes:
    key = hashlib.sha256(url.encode()).hexdigest()
    path = settings.cache_path / "google-fonts" / f"{key}.{extension}"
    try:
        return path.read_bytes()
    except FileNotFoundError:
        pass
    except OSError:
        logger.warning("Could not read Google Fonts cache key=%s", key, exc_info=True)

    body = bytearray()
    try:
        with httpx.stream("GET", url, headers={"User-Agent": CSS_USER_AGENT}, timeout=4) as response:
            response.raise_for_status()
            if extension == "css" and not response.headers.get("content-type", "").startswith("text/css"):
                raise FontUnavailable("Unexpected Google Fonts stylesheet type")
            for chunk in response.iter_bytes():
                if len(body) + len(chunk) > MAX_DOWNLOAD_BYTES:
                    raise FontUnavailable("Google font resource exceeds size limit")
                body.extend(chunk)
    except httpx.HTTPError as exc:
        raise FontUnavailable("Google font download failed") from exc

    if extension == "css":
        try:
            valid = CSS_FONT_URL.search(body.decode("utf-8"))
        except UnicodeDecodeError:
            valid = False
    else:
        valid = body.startswith(b"wOF2")
    if not valid:
        raise FontUnavailable("Unexpected Google Fonts response")

    temp_path = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            temp_path = Path(temp.name)
            temp.write(body)
        temp_path.replace(path)
    except OSError:
        logger.warning("Could not write Google Fonts cache key=%s", key, exc_info=True)
        if temp_path is not None:
            with suppress(OSError):
                temp_path.unlink(missing_ok=True)
    return bytes(body)
