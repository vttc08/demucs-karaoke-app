# Custom Lyrics Providers

The app can load your own fallback lyrics providers at runtime from local Python files or directories.

![alt text](../assets/images/custom.webp)

## Configuration

Set `LYRICS_PROVIDER_CUSTOM_PATHS` to a comma-separated list of folders or Python files:

```bash
LYRICS_PROVIDER_CUSTOM_PATHS=/app/custom_lyrics,/mnt/shared/lyrics_provider.py
```

### Docker

For Docker, you must mount your custom provider files into the container and set the `LYRICS_PROVIDER_CUSTOM_PATHS` using container paths.

```yaml
      LYRICS_PROVIDER_CUSTOM_PATHS: /app/custom_lyrics
    volumes:
      - ./custom_lyrics:/app/custom_lyrics
```

### API tokens

If your provider requires a token and you want to configure it, set the token in the project’s private `.env` file, for example `MY_LYRICS_TOKEN=your-token-here`. Read it in the provider with

```python
import os

token = os.getenv("MY_LYRICS_TOKEN")
```

- **Local** — Restart Karaoke with `uv run --env-file .env python main.py`.
- **Docker** — The supplied Compose file loads `.env`. With a custom Compose file, add `env_file: .env` to the `karaoke` service. Apply changes with `docker compose up -d karaoke`.

## Contract

Use AI to write a custom lyrics provider (copy this template)
```
I want you to help me write a custom lyrics provider plugin based on the specifications. Please fetch this URL https://raw.githubusercontent.com/vttc08/demucs-karaoke-app/refs/heads/main/custom_lyrics_providers.md for which explains the requirements and structure of a custom lyrics provider, including the InferredSong input and the LyricsPayload output. I will include information about the lyrics provider I want to create, and you will generate the code for it. Please ensure that the generated code adheres to the requirements and structure outlined in the provided documentation.
```

Each provider module should define one provider class, usually named `LyricsProvider` or `CustomLyricsProvider`.

Required shape:

```python
from services.lyrics_types import InferredSong, LyricsPayload


class LyricsProvider:
    name = "hello-world"

    async def fetch(self, inferred_song: InferredSong, **kwargs):
        # Implement your lyrics lookup, proxy rotation, caching, etc. here.
        return LyricsPayload()
```

Requirements:

- The class must be constructible with no arguments.
- `name` must be a non-empty string.
- `fetch(...)` must be `async` (synchronous functions can be wrapped with `asyncio.to_thread`).
- `fetch(...)` receives the normalized song metadata as `inferred_song`.
- The loader also passes keyword hints such as `title` and `artist`, so custom implementations should accept `**kwargs` even if they do not use them.
- If a provider cannot find a match, it must return `None`.
- Optional `timeout_seconds` class attribute: how long the app waits for `fetch(...)`. The default is 5 seconds. A provider that times out or raises is paused for 30 seconds, doubling up to 5 minutes after repeated failures, and is not called during that pause.
- Optional `is_configured()` method: return `False` (for example, when an API key is missing) to have the provider skipped.

## Order, primary provider, and reloading

- Custom providers appear in **Settings > Downloads > Lyrics Providers** next to the built-in ones (`musixmatch`, `netease`, `lrclib`, `betterlyrics`, `binilyrics`, `kugou`, `lyricsplus`). Choose the **Default provider** from the dropdown. Under **Backup providers**, enable the others you want to use and set their order.
- Better Lyrics and BiniLyrics are disabled by default. Enable them here for line-synced lyrics and word-timed TTML when available.
- KuGou and LyricsPlus are also disabled by default. KuGou covers Chinese songs well with per-character timing; LyricsPlus returns JSON with syllable timing. Both add a word-timed Lyricsfile alternative.
- The primary provider is tried alone first, and any result it returns is used. If it finds nothing, the other enabled providers are tried from top to bottom, 3 at a time. Once the best result so far is synced and scores 100 or more, the remaining providers are skipped, so put your favourite providers near the top.
- If a custom provider's `name` matches a built-in provider (for example `name = "musixmatch"`), it **replaces** that built-in. Use this to patch a broken provider without waiting for an app update.
- Provider files are reloaded automatically when they change on disk, so edits take effect on the next lyrics lookup without restarting the app.

## Function Input (`InferredSong`)

`InferredSong` is the app's best-effort, cleaned-up song description. For lyrics lookups, the important fields are:

- `title`: the normalized song title
- `artist`: the normalized artist name, when the app could infer one
- `source`: where the metadata came from, such as YouTube or another input path


## Return Type (`LyricsPayload` or `None`)


`LyricsPayload` is the structured return type for providers that want to be more explicit.

It contains:

- `lyrics`: the lyrics text itself (multi-line string)
- `is_synced`: whether the lyrics have timestamps
- `provider`: a short provider name, like `hello-world`
- `inferred_song`: the `InferredSong` that was used for the lookup
- `provider_score`: confidence score used internally when the app compares multiple fallback matches
    - range between 0 to 250, where higher is better
- `provider_details`: optional extra metadata for debugging or future use
- `isrc`: optional recording ID (ISRC). When it is set, the app can add a word-timed TTML upgrade (see below)
- `alternatives`: optional tuple of `LyricsAlternative` values when the provider
  can offer another representation of the same result. The first/base lyrics
  remain the safe default for processing; the UI may choose a TTML alternative
  and retain the base LRC for downgrade.

Example provider with an optional TTML upgrade:

```python
from services.lyrics_types import InferredSong, LyricsAlternative, LyricsPayload


class LyricsProvider:
    name = "example"

    async def fetch(self, inferred_song: InferredSong, **kwargs):
        lrc = "[00:01.00]Original synced lyrics"
        ttml = "<tt>...valid timed TTML...</tt>"
        return LyricsPayload(
            lyrics=lrc,
            is_synced=True,
            provider=self.name,
            inferred_song=inferred_song,
            alternatives=(
                LyricsAlternative(
                    lyrics=ttml,
                    format="ttml",
                    provider=self.name,
                    is_synced=True,
                ),
            ),
        )
```

The built-in Musixmatch provider uses this contract for its optional TTML
upgrade. Upgrade failures are treated as a missing alternative, so the base
lyrics result remains usable.

### Supported alternative formats

| `format` | Content | Notes |
|---|---|---|
| `ttml` | Raw TTML XML | Every lyric line needs word-level `<span begin end>` timing |
| `lyricsfile` | Raw [Lyricsfile 1.0](https://github.com/tranxuanthang/lyricsfile/blob/main/SPECIFICATION.md) YAML, as served by LRCLIB | Each line and each word in its `words` list needs its own `start_ms` |
| `auto` | Either of the above | The app detects the format from the content |

Return the raw text and do not convert it yourself. The app checks every alternative when lyrics are looked up. Alternatives with an unknown format or without word-level timing are dropped, and the base lyrics are still used. When the song is saved, word-timed alternatives are converted to the app's JSON lyrics format.

Lyricsfile input is limited to 262,144 characters and 32 nesting levels. Omit YAML aliases and merge keys.

Example returning a Lyricsfile alternative:

```python
from services.lyrics_types import InferredSong, LyricsAlternative, LyricsPayload


class LyricsProvider:
    name = "my-lrclib-mirror"

    async def fetch(self, inferred_song: InferredSong, **kwargs):
        row = ...  # your API response
        alternatives = ()
        if row.get("lyricsfile"):
            alternatives = (
                LyricsAlternative(
                    lyrics=row["lyricsfile"],  # raw YAML string
                    format="lyricsfile",
                    provider=self.name,
                    is_synced=True,
                ),
            )
        return LyricsPayload(
            lyrics=row["syncedLyrics"],
            is_synced=True,
            provider=self.name,
            inferred_song=inferred_song,
            provider_score=120,
            alternatives=alternatives,
        )
```

### Free TTML upgrade by ISRC

If your synced lyrics have no word-timed alternative yet and your source knows the recording's ISRC, set `isrc="USUM72403305"` on the `LyricsPayload`. When your result is selected, the app tries to fetch word-timed TTML for that ISRC from `LYRICS_TTML_STORAGE_URL` and offers it as an upgrade. If you fetch it yourself, set `isrc_ttml_attempted=True` on the payload even when the lookup returns `None`. This avoids a second request for the same recording.

```python
from services.lyrics_upgrades import fetch_ttml_by_isrc

ttml = await fetch_ttml_by_isrc("USUM72403305")  # None when unavailable
```

## Implementation Notes

- Use `httpx` for web requests when your provider talks to an HTTP API.
- Use `subprocess` if your provider shells out to another program.
- A custom provider can also proxy to a dedicated lyrics web server.

## HelloWorld Example

```python
from services.lyrics_types import InferredSong, LyricsPayload
# import other libraries such as httpx, subprocess, etc. if needed

class LyricsProvider:
    name = "hello-world"

    async def fetch(self, inferred_song: InferredSong, **kwargs):
        # support both inferred_song and kwargs for title/artist hints
        title = inferred_song.title or kwargs.get("title")
        artist = inferred_song.artist or kwargs.get("artist")
        
        # Your custom logic goes here
        # lyrics = find_lyrics(title, artist)
        # is_synced = check_if_synced(lyrics)
        # score = calculate_provider_score(lyrics)

        return LyricsPayload(
            lyrics="""[00:00.00]Hello world
[00:02.00]From a custom provider
[00:04.00]This is just an example""",
            is_synced=is_synced,
            provider="hello-world",
            inferred_song=inferred_song,
            provider_score=250
        )
```

- you must import the types from `services.lyrics_types` otherwise the loader will not recognize your provider
- other variables like authentication, proxy etc. can be declared in the class constructor or attributes
- `lyrics` must be a multi-line string, not a file/path/URL reference.
- `is_synced` of `False` indicate it's a plain text lyrics, while `True` indicates it has timestamps.
- do not return a `LyricsPayload` with empty lyrics; return `None` instead.
- do not return an empty or zero score if you want apps to consider your provider as a fallback; use a score of 1 or higher.
- A score of 250 is the maximum for a fallback match. The default provider can still win first, and later backup providers may never be called.

