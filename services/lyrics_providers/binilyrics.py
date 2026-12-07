"""BiniLyrics metadata search and same-origin TTML download."""
import re

import httpx

from config import settings
from services.lyrics_types import CLIENT_USER_AGENT, InferredSong, LyricsPayload, build_httpx_client_kwargs
from services.lyrics_providers.ttml_payload import ttml_payload


class BiniLyricsProvider:
    name = "binilyrics"

    async def fetch(self, inferred_song: InferredSong, **kwargs) -> LyricsPayload | None:
        if not inferred_song.title or not inferred_song.artist:
            return None
        endpoint = httpx.URL(settings.binilyrics_api_url)
        params = {"track": inferred_song.title, "artist": inferred_song.artist}
        if inferred_song.duration:
            params["duration"] = str(inferred_song.duration)
        async with httpx.AsyncClient(
            headers={"User-Agent": CLIENT_USER_AGENT}, **build_httpx_client_kwargs(5)
        ) as client:
            response = await client.get(endpoint, params=params)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            row = _match_recording(response.json().get("results", []), inferred_song)
            if row is None:
                return None
            path = row.get("lyricsUrl")
            if not isinstance(path, str) or not path.strip():
                return None
            url = endpoint.join(path)
            if (url.scheme, url.netloc) != (endpoint.scheme, endpoint.netloc) or url.userinfo:
                return None
            response = await client.get(url)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            isrc = str(row.get("isrc") or "").upper()
            return ttml_payload(
                self.name, inferred_song, response.text,
                isrc if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3}[0-9]{7}", isrc) else None,
            )


def _match_recording(rows: list, song: InferredSong) -> dict | None:
    title = song.title.strip().casefold()
    artist = (song.artist or "").strip().casefold()
    matches = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_title = str(row.get("track_name") or "").strip().casefold()
        row_artist = str(row.get("artist_name") or "").strip().casefold()
        if row_title != title or row_artist != artist:
            continue
        delta = 0.0
        if song.duration:
            try:
                delta = abs(float(row["duration"]) - song.duration)
            except (KeyError, TypeError, ValueError):
                continue
            if not 0 <= delta <= 4:
                continue
        matches.append((delta, row))
    if not matches:
        return None
    if not song.duration and len(matches) > 1:
        # Catalog editions can have different ISRCs but the same track length.
        length = matches[0][1].get("duration")
        if not isinstance(length, (int, float)) or length <= 0:
            return None
        if any(row.get("duration") != length for _, row in matches):
            return None
    return min(matches, key=lambda match: match[0])[1]
