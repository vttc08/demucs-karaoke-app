# Downloads

![Downloads settings](../assets/images/settings/downloads.webp){ width="400" }

Use this section to control yt-dlp download preferences, proxy routing, concurrent search, and lyrics providers. These settings can also be configured with [environment variables](environments.md) when a deployment needs fixed values.

### yt-dlp video codec

An optional video codec preference for yt-dlp. Leave this empty to use yt-dlp's default selection. 

Apple devices browser have limited codecs support, set it to `avc` in case of video playback issues.

### yt-dlp video resolution

The maximum preferred video resolution. Choose `Default` to keep the current behavior, or select `360p`, `480p`, `720p`, `1080p`, or `2160p` to cap video downloads at that resolution or below.

### yt-dlp proxy URL

An optional proxy URL for yt-dlp and related outbound requests. HTTP, HTTPS, SOCKS4, and SOCKS5 proxy URLs are supported. Leave this empty to connect directly.

### yt-dlp version

Use **Check version** to display the installed yt-dlp version. **Update yt-dlp** installs the stable release, while **Install yt-dlp Nightly** installs the nightly release. Update yt-dlp when a provider changes or when the current version no longer works with a video source.

For Docker, set `YTDLP_PATH=/data/tools/yt-dlp` and keep `/data` mounted to persistent storage so updates survive container replacement. See [environment variables](environments.md#downloads-and-external-tools) for details.

### Parallel YouTube Search

Search the original query and a karaoke variant at the same time. This can return more useful results, but it creates additional outbound requests.

### Lyrics providers

This list shows every lyrics provider: the built-in ones (Musixmatch, NetEase, LRCLIB) and any [custom providers](custom-lyrics-provider.md) you have installed.

- **Primary**: the provider that is tried first. If it finds lyrics, they are used straight away. By default this is Musixmatch, which needs `MUSIXMATCH_TOKEN`.
- **Order**: if the primary finds nothing, the other enabled providers are tried from top to bottom, 3 at a time. Once a group finds good synced lyrics, the rest are skipped. Use the arrows to move the providers you trust most to the top.
- **Enabled**: turn a provider off when it is unavailable or when you do not want it used during lyrics searches.

A provider that is too slow or fails is paused for a short time (30 seconds, growing to 5 minutes if it keeps failing). While paused it shows a "cooling down" badge. A "needs token" badge means the provider is not set up and will be skipped.
