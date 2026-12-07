"""Better Lyrics metadata lookup and native TTML."""
import httpx

from config import settings
from services.lyrics_types import CLIENT_USER_AGENT, InferredSong, LyricsPayload, build_httpx_client_kwargs
from services.lyrics_providers.ttml_payload import ttml_payload


class BetterLyricsProvider:
    name = "betterlyrics"

    async def fetch(self, inferred_song: InferredSong, **kwargs) -> LyricsPayload | None:
        if not inferred_song.title or not inferred_song.artist:
            return None
        url = settings.betterlyrics_api_url.rstrip("/") + "/getLyrics"
        headers = {"User-Agent": CLIENT_USER_AGENT}
        if settings.betterlyrics_api_key:
            headers["X-API-Key"] = settings.betterlyrics_api_key
        params = {"s": inferred_song.title, "a": inferred_song.artist}
        async with httpx.AsyncClient(**build_httpx_client_kwargs(5)) as client:
            response = None
            if inferred_song.duration:
                response = await client.get(url, params={**params, "d": str(inferred_song.duration)}, headers=headers)
                if response.status_code == 404:
                    # The server matches ``d`` within 2s, but a music video's
                    # length includes intros and outros. Retry by metadata;
                    # ttml_payload still rejects recordings longer than the media.
                    response = None
            if response is None:
                response = await client.get(url, params=params, headers=headers)
        if response.status_code == 404 or (response.status_code == 401 and not settings.betterlyrics_api_key):
            return None
        response.raise_for_status()
        data = response.json()
        return ttml_payload(self.name, inferred_song, data.get("ttml") if isinstance(data, dict) else None)
