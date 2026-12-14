# Lyrics provider investigation for card 229

**Start with Better Lyrics for native timing.** A public metadata lookup for BTS’s *Dynamite* returned a TTML document that passed Karaoke’s own word-timing check. It needs one request, accepts the title and artist Karaoke already has, and requires no proprietary timing decoder for that route. AMLL is a second candidate for community TTML. For improving existing results, Musixmatch richsync and NetEase YRC belong in their existing adapters.

## Integration with Karaoke

Use a no-argument class with a stable `name` and `async fetch(inferred_song, **kwargs)`. The guaranteed song fields are title, optional artist, and metadata source. Duration, album, service-specific IDs and ISRC are not fields on this object. Omit optional filters when unknown. If a service requires duration for a reliable match, pass the known media duration through the resolver first or skip the lookup. Never substitute zero for an unknown duration. Compare the returned recording with the requested title and artist before scoring a match, especially for live versions, covers and remixes.

Return `None` on a clean miss. Return a `LyricsPayload` with a positive match score, the inferred song, provider name and nonempty plain text or line LRC. Set `is_synced` from actual line timestamps. For TTML-only hits, derive the base from the timed paragraphs, preserving punctuation and spaces, and attach the original document as a `LyricsAlternative(format="ttml", is_synced=True, ...)` when it passes the word check. Line-only TTML still provides a synced base. A malformed word layer should cost only the upgrade.

For proprietary formats, decode native timestamps and emit a Lyricsfile 1.0 alternative with metadata, lines and explicitly timed words. Preserve character/syllable boundaries and spacing. Enhanced LRC, raw QRC and arbitrary provider JSON are not accepted alternative formats. Verify the result with the existing Lyricsfile parser before offering it. Carry a verified ISRC in the payload so the built-in post-selection upgrader can use the configured TTML store. Keep upstream credits in provider details and account for any required visible attribution before enabling a source. [Plugin contract](../custom_lyrics_providers.md) · [Provider boundary](decisions/001-modular-lyrics-provider-boundary.md)

Use one provider name per compatible API, independent of hostname. A custom module can read its operator-supplied base URL at construction and join fixed route paths to it. If exposed in Settings, persist the URL through runtime settings. Configure credentials per origin. Alternate hosts for LyricsPlus or Better Lyrics should each be selectable under the same name. Unison and Better Lyrics need different response handling even though they share operators. Primary selection, ordering, custom overrides, and reload on edits are already documented features of Karaoke. [Provider configuration](../custom_lyrics_providers.md#order-primary-provider-and-reloading)

## 1. LiriQo

The public integration is an HTTP service. Send `GET /v1/lyrics?title=…&artist=…`, optionally with duration in seconds, or use a known video ID or ISRC. The documented response has `metadata.isrc`, a selected `primary` track and `tracks[]`. Each track can have plain text, timed lines with millisecond start/end, and nested timed words. Build the base and word alternative from the **same track**. Use actual words and their timing, as a track’s `syncLevel` alone cannot establish coverage. Keep the returned provider and upstream attribution. Identify the app with its real User-Agent and stable X-Client-ID, both mandatory from January 7, 2027. Respect Retry-After on throttling. [API and response example](https://github.com/AlFarrizi-Studio/LiriQo/blob/c311015/README.md) · [Hosted service terms](https://github.com/AlFarrizi-Studio/LiriQo/blob/c311015/TERMS_OF_SERVICE.md)

One adapter reaches Apple Music, Unison, NetEase, PetitLyrics, KuGou, Kuwo, Migu, QQ Music, LRCLib and YouTube Music. Kuwo and Migu add character-timed sources absent from the other projects’ direct integrations. LyricFind and Musixmatch may be credits on YouTube Music results. The advertised LRC, plain and TTML export routes are alternatives to the JSON API. A single JSON fetch avoids matching the song independently for each representation. The public repository documents the API and publishes a parser. A compatible self-hosted server implementation was not established.

## 2. Myzel394’s Navidrome Musixmatch plugin

Karaoke already queries the mobile macro, refreshes its token, extracts synced subtitles or plain lyrics, and can upgrade by ISRC. The Navidrome plugin first uses track.search to identify candidate track IDs, requests macro.subtitles.get by ID, and falls back to a metadata macro query. Its optional website fallback requires a configured user token and reads embedded page JSON. The desktop gateway exists in source but is disabled. The transferable improvement is candidate identity checking when the metadata macro picks the wrong version. Keep one Musixmatch provider. [Plugin lookup sequence](https://github.com/Myzel394/navidrome-musixmatch-plugin/blob/65686da/plugin/musixmatch/README.md) · [Karaoke adapter](../services/lyrics_providers/musixmatch.py)

## 3. Canticle

Canticle writes library sidecars and runs a queue. Its three lyrics clients supply more useful integration points than invoking the whole CLI during a lookup. [Project and supported providers](https://github.com/sydlexius/canticle/tree/b341a0c)

| Client | Request and output | Karaoke implementation |
|---|---|---|
| Musixmatch | The bundled macro can include track.richsync with a JSON-encoded richsync_body. Each line has a start time and chunks with offsets relative to it. | Karaoke already requests this optional call. Decode its body, compute absolute starts, verify agreement with the base subtitles and attach a word alternative. Keep the ISRC upgrade path for tracks without usable richsync. |
| PetitLyrics | Form POST by title, artist and lyrics tier. Returned XML carries encoded lyricsData. WSY supplies timed segments, lower tiers can supply line or plain text. | Share one PetitLyrics integration with item 4. Enable direct access only with a client identity suitable for this app. Preserve Japanese character timing. |
| YouTube Music InnerTube | Resolve a video and lyrics browse ID, then read the lyrics renderer. Canticle handles timestamped line cues and upstream credit. | Share one YouTube Music adapter with item 4. Generate LRC for timed cues, plain text for an untimed renderer. |

[Richsync decoding](https://github.com/sydlexius/canticle/tree/b341a0c/internal/musixmatch) · [PetitLyrics client](https://github.com/sydlexius/canticle/tree/b341a0c/internal/petitlyrics) · [InnerTube client](https://github.com/sydlexius/canticle/tree/b341a0c/internal/innertube)

## 4. All sixteen sources in ranokay’s Better Lyrics plugin

The following contracts come from the individual Go clients. The timing grades describe what those clients can read. Availability varies by recording and host. [Source implementations](https://github.com/ranokay/navidrome-better-lyrics-plugin/tree/33a87a9/internal/source) · [Provider matrix and host aliases](https://github.com/ranokay/navidrome-better-lyrics-plugin/blob/33a87a9/README.md)

| Source | Lookup and wire result | Karaoke handling |
|---|---|---|
| Better Lyrics | GET /getLyrics with a=artist, s=title, optional al and d. JSON ttml. Cached public results are available; optional API key. | Line base and raw TTML upgrade. Make the Better Lyrics API origin configurable. boidu.dev and betterlyrics.org deployments share this contract. |
| Portato (QQ) | Same query on /qq/getLyrics. JSON lyrics contains QRC, possibly in XML LyricContent. | Second route of the same adapter. Decode the XML envelope and QRC timings to line LRC and a word alternative. |
| Legato (KuGou) | Same query on /kugou/getLyrics. JSON lyrics contains LRC. | Third route. Return line LRC. This endpoint does not promise the native word KRC available through other services. |
| Unison | GET /lyrics with song, artist and optional album/duration. JSON success plus data.lyrics, format and language. | Dispatch TTML, LRC or plain by format. Preserve community attribution. Configurable Unison origin. |
| BiniLyrics | GET the API root with track, artist and duration in seconds. Match results by title, artist and duration. Rows carry ISRC and lyricsUrl pointing to TTML. | Fetch a validated lyric URL with redirects restricted to expected hosts. Carry ISRC. This provides metadata discovery for the Apple-style store; a separate lrc.red provider adds no lookup capability. |
| AMLL | GET /v1/lyrics/search with musicName and artistName. Choose a matching data.items entry, then GET /v1/lyrics/get with id and format=ttml. Read data.lyrics. | Community search provider with line base and optional original TTML. |
| LunaBeat | Fetch /api/v1/manifest.json and /api/v1/songs.json from a static hub. Match song title and artist aliases, then fetch its indexed TTML path. | One configurable hub root. Resolve paths within that root, cache index by revision, derive base from TTML. Upstream ships this disabled over licensing uncertainty. |
| Apple Music (Lyrically) | iTunes Search returns trackId and trackTimeMillis; GET Paxsenix /apple-music/lyrics by ID. | Same adapter as item 5. |
| NetEase | /api/cloudsearch/pc returns track IDs. /api/song/lyric/v1 can return native YRC alongside LRC. | Extend Karaoke’s NetEase provider for YRC word times. Keep original LRC as base. |
| Soda (Luna) | Search /luna/search/track, match result_groups entries, then request /luna/h5/seo_track. lyric.type identifies the encoding of lyric.content. | Parse KRC for words or use LRC directly. Independent of the similarly named static LunaBeat hub. |
| PetitLyrics | POST GetPetitLyricsData.php with key_title, key_artist, lyricsType and client identity. XML lyricsData requires decoding. | Same source as Canticle. The plugin does not decode every binary line-tier response. Skip unknown encodings. |
| LRCLib | Metadata search returns syncedLyrics, plainLyrics and optionally hasWordSync plus lyricsfile. | Already supported, including raw Lyricsfile upgrades. |
| Lyricify | Resolve title/artist to ISRC via credits.fm /v1/resolve/track. The Lyricify mobile endpoint returns text in LYL format plus offset and instrumental status. | Requires a native LYL decoder with offset handling. The reference uses a mobile client identity; establish supported access before implementing. |
| LyricsPlus | GET /v2/lyrics/get with title, artist, duration in seconds and source=apple,lyricsplus. JSON lyrics[] rows have text, time, duration and optional syllabus[] tokens. Both time fields are absolute milliseconds; end is time + duration. | One configurable instance URL covers binimum.org and atomix.one deployments. Render timed rows as LRC and tokens as a Lyricsfile alternative. |
| YouTube Music | InnerTube search → next → browse resolves a matching video’s lyrics tab. This plugin extracts plain text. | Reuse the Canticle investigation for timestamped responses and retain this plain fallback. |
| Genius | GET /api/search by query, match song hits, follow the Genius song URL and extract lyric containers from HTML. | Plain fallback only. A search hit or an instrumental page alone supplies no lyric text. |

## 5. Paxsenix Lyrically

The published endpoint list marks **Apple Music public**. Resolve title/artist against iTunes first and verify the recording, then send its numeric ID to /apple-music/lyrics. The reference client reads ttmlContent, elrc and plain. Prefer original word-timed TTML, derive line LRC from available timings, or return plain when necessary. Enhanced LRC alone needs explicit token parsing for a word upgrade. [Public endpoint catalog](https://lyrics.paxsenix.org/) · [Apple client and response fields](https://github.com/ranokay/navidrome-better-lyrics-plugin/blob/33a87a9/internal/source/lyrically.go)

The catalog lists Spotify (synced), YouTube Music, NetEase (syllable/line), QQ (synced), Genius (plain), Deezer (synced/plain), Musixmatch (subtitle/synced) and KuGou (syllable/line) as restricted. Search routes are listed for Spotify, YouTube, NetEase, QQ and KuGou. Use an approved integration before depending on those routes. Their precise payloads and access were not verified. In particular, Spotify and Deezer could add coverage, but a catalog entry alone does not establish word timing. [Service access and provider list](https://lyrics.paxsenix.org/)

## Verification and first implementation

Public probes on December 7, 2026 used one reference recording per route. Better Lyrics returned HTTP 200 and a 76,102-character TTML string for Dynamite/BTS that passed services.ttml_parser.has_word_level_timing. AMLL search returned HTTP 200 with data.items and pagination; the lyric retrieval step was source-reviewed. Paxsenix’s own Apple playground ID 1440829137 returned HTTP 503. LiriQo’s documented example video ID with fast=1 timed out after 12 seconds. Those last two results leave live lyric payloads unconfirmed. The remaining contracts above were inspected in upstream source, without testing every catalog.

For the first Better Lyrics adapter, test a word-timed hit, a line-only hit, a clean miss, and malformed word data with a usable line base. Exercise the provider through the custom loader and save the chosen alternative, then verify downgrade restores the original line LRC. For configurable instances, run the same fixture against two base URLs and verify only the selected host receives the lookup.

## Independent review and second implementation pass (December 7, 2026)

A second review exercised every built-in provider against 18 recordings from the home media library: 10 English, including a feature credit and a multi-artist release, and 8 Chinese, including Cantonese and Traditional-script metadata. Requests passed the real media duration. The probe called each provider's `fetch` directly and validated alternatives with `validate_alternatives`.

**Findings in the first pass, now fixed**

- **Media duration was treated as the recording length.** `InferredSong.duration` comes from the queued media, which is often a music video longer than the audio track. With a 298-second Beat It video, both new providers missed: Better Lyrics returned `404 no tracks within 2000ms`, BiniLyrics' ±4 s filter dropped the right row, and `ttml_to_lrc` rejected `body/@dur`. Duration is now an upper bound. A recording longer than the media, such as an extended or live version, is still rejected. Better Lyrics and LyricsPlus retry once without the duration after a 404. BiniLyrics accepts a shorter row only when the candidate editions are unambiguous.
- **Musixmatch rejected Traditional/Simplified spellings of the same song.** For example, 大约在冬季/齐秦 and 大約在冬季/齊秦 had similarity 0.80/0.50. Match text is now converted to Simplified with OpenCC before comparison. That song now resolves with a TTML upgrade.
- **Musixmatch richsync was requested but never decoded.** `optional_calls=track.richsync` already returned word timing for tracks without a lyrics-storage TTML, for example *Wish You Were Here* and *11 Beers*.
- **NetEase YRC was available but not requested.** Adding `yv=-1` to the existing weapi and legacy lyric calls returns YRC without an extra request.
- **The resolver discarded word timing from lower-scored providers.** Provider scores are not on one scale: NetEase reports 210–240, the others 120–152. So a NetEase line-only result for *Beat It* beat KuGou's word-timed result. Among synced results at or above the good-enough score, the resolver now prefers one that carries a validated word-timed alternative. Alternatives are validated per candidate, so malformed word layers do not count.
- Better Lyrics only serves cached songs without an API key: uncached queries return 401. It and BiniLyrics missed 7 of 8 Chinese songs. Neither is a Chinese-coverage source.

**Shapes implemented**

| Provider | Wire shape | Timing model | Output |
|---|---|---|---|
| Musixmatch richsync | JSON string inside the macro response; lines `{ts, te, l:[{c, o}]}` | Chunk offsets relative to line `ts`; spaces are separate chunks | Lyricsfile alternative, only when its text agrees (≥0.8) with the subtitle base |
| NetEase YRC | Text lines `[start,dur](start,dur,0)text…`, JSON credit lines `{"t":…}` | Absolute per word/character | Lyricsfile alternative; LRC base unchanged |
| KuGou (`kugou`, new) | `GET /search` → candidates; `GET /download` → base64 `krc1` + XOR key + zlib | KRC `<offset,dur,0>` relative to the line | Line LRC + Lyricsfile alternative |
| LyricsPlus (`lyricsplus`, new) | `GET /v2/lyrics/get` JSON `lyrics[]` with `syllabus[]` | Absolute ms per row and token; background tokens skipped | Line LRC + Lyricsfile alternative for `type=Word` |

All four share `services/lyricsfile_builder.py`. Word text keeps its source spacing, so Chinese stays unspaced and Latin words keep their separators. Every alternative is checked with `lyricsfile_parser.has_word_level_timing` before it is offered. KuGou and LyricsPlus start disabled like the other recent providers. KuGou requires an exact or near-exact title match, an artist found in the singer field, and a recording no longer than the media.

KRC files open with timed lines that are not sung. These are a `Title - Artist` heading, credits (`词：`, `作曲：`, `编曲：`, `制作人：`, `OP：`/`SP：`, `Lyrics by：`, `Produced by：`) and sometimes a `【未经许可…】` notice. Because they carry word timing, they showed up as sung lines in both the LRC and the Lyricsfile layer. `strip_leading_credits` drops only that opening run. A heading counts only as the first line, either side of ` - ` may name the song or the singer, and brackets are ignored. So the title sung later in the song, or a credit-shaped line after the lyrics start, is kept. On the 14 sample songs KuGou matched, every result now starts on the first sung line.

**Word-timed coverage on the 18-song sample** (any alternative that passes validation)

| | Before | After |
|---|---|---|
| English (10) | 9 (lyrics-storage, LRCLib Lyricsfile, Better Lyrics/BiniLyrics TTML; none for *On My Way*) | 10 (NetEase YRC and LyricsPlus add *On My Way*; Musixmatch richsync covers 8, KuGou 8) |
| Chinese (8) | 2 (*Mojito* and *忘情水* via lyrics-storage/LRCLib) | 8 (KuGou all 8; LyricsPlus 6; NetEase YRC 4; lyrics-storage adds 大约在冬季 after the Musixmatch match fix) |

**Not implemented in this pass**

- AMLL: the documented host served an HTML app at `/v1/lyrics/search`; the API origin needs confirming.
- Portato/QQ: requires an API key for uncached queries.
- LiriQo and Paxsenix: live payloads remained unconfirmed, as noted in the first pass.
- NetEase still includes credit lines (作词/作曲) in the line LRC, as its app does. KuGou now removes them (see below).
