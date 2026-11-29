# Metadata inference: keyless provider research (issue #8)

Date: 2026-11-26. Context: Last.fm keys will need a Pro owner from 2026-12-01, so we need keyless fallbacks for `YouTubeTitleInferrer`.

## Method

- **Corpus:** 132 unique YouTube results from 45 `yt-dlp` flat searches (top 3 each). The searches covered 22 songs from the home library (12 English, 10 Mandarin/Cantonese), using queries like `"<title> karaoke"` and `"<artist> <title>"`. The corpus includes official videos, karaoke channels, lyric uploads, live/TV performances, covers, pinyin-only titles, Topic/Art-track uploads and off-target results (Barbatuques, Elvis, Hindi karaoke). Each result was hand-labelled with its real artist/title, with aliases for traditional/simplified, English and pinyin forms.
- **Baseline:** the current repo inferrer with no key (`regex`/`input`).
- **Providers:** each received the same cleaned query. The cleaner strips `()[]〈〉「」` blocks, `feat.` credits, and karaoke/KTV/伴奏/歌词 noise, and turns `《title》` into a title part.
- **Gated acceptance**, used for every provider:
  - The candidate title must appear in the YouTube title.
  - The candidate artist must appear in the title or channel. For a single-part (title-only) query, an exact title in the top 3 with a duration within ±15 s is accepted instead.
  - Candidates marked karaoke, cover, remix or instrumental are rejected unless the video is one.
- **Scoring:** "Correct" means both artist and title are right. "Wrong" means a wrong artist was returned, which is a false positive. "Title only" means the title was right but no artist was returned.

## Results (132 titles)

| Strategy | Correct | Wrong | Title only | No result | Median latency | Errors |
|---|---|---|---|---|---|---|
| Local only (current code) | 72 | 27 | 33 | 0 | 0 | – |
| **YouTube Music (`ytmusicapi`), gated** | **105** | **0** | 0 | 27 | 413 ms | 0 |
| Deezer `/search`, gated | 91 | 2 | 0 | 39 | 430 ms | 0 |
| LRCLIB `/api/search`, gated | 93 | 4 | 0 | 35 | 354 ms | 26 × 429 in the first unthrottled pass |
| iTunes Search, gated | 75 | 7 | 0 | 50 | 3.4 s (throttled to about 20/min) | 0 |
| MusicBrainz recording search, gated | 44 | 0 | 0 | 88 | 1.6 s | 22/95 queries (11 × 503, 11 × 10 s timeout) at 1 req/s |
| NetEase legacy `api/search/get` | 4 | 0 | 0 | 128 | 522 ms | ignores the query and returns trending songs |

Cascades (gated provider, then local fallback):

| Cascade | Correct | Wrong | Title only |
|---|---|---|---|
| Deezer → local | 101 | 9 | 22 |
| LRCLIB → local | 101 | 14 | 17 |
| Deezer → LRCLIB → local | 108 | 9 | 15 |
| YTMusic → Deezer → local | 117 | 6 | 9 |
| YTMusic → Deezer → LRCLIB → local | 119 | 7 | 6 |

Almost every remaining "wrong" result in a cascade comes from the **local fallback**, not from a provider.

## Findings

**Gating matters more than the choice of provider.** Taking the raw top result produced 10–128 false positives per provider. With the evidence gate, YTMusic produced 0, Deezer 2 and LRCLIB 4. The current Last.fm path has no minimum score.

**YouTube Music** has the best coverage and handles CJK well, because it is the same catalog as the videos. It is keyless but unofficial: `ytmusicapi` scrapes an internal API and adds a pure-Python dependency that can break. It lacked some tracks from this network (Ava Max, 曲婉婷). It credits Cantonese songs under romanized names (`Miriam Yeung`), so the gate safely rejects them when the title is in Chinese script. yt-dlp's own `music.youtube.com/search` flat mode returns titles but no artist, so it cannot replace `ytmusicapi`.

**Deezer** is an official, documented, keyless API (about 50 requests per 5 s). It is very good for English. For CJK it often returns pinyin titles, which are the right song but awkward for lyric lookup. Its two false positives were pinyin-titled covers.

**LRCLIB** is already integrated, and its results could be shared with the lyrics fetch. Two problems showed up:
1. It returned 429 after about 70 back-to-back searches. Responses expose a `Retry-After` header, which must be honoured, and searches must be cached and shared.
2. Its catalog is user-submitted. Some false positives were swapped or garbage entries, such as artist `In The End`, title `Linkin Park`, and artist `LatinHype`, title `Taylor Swift - Enchanted`.

**MusicBrainz** has no popularity ranking (top-1 accuracy was 13/132), and a quarter of its requests failed at 1 req/s. It is not suitable for interactive inference.

**iTunes** is slow under its rate limit and had the most false positives among the gated providers. It is not recommended.

**yt-dlp music fields:** `track`/`artist` only appear on Topic/Art-track uploads, and only in full extraction, not flat search. Five of the ten videos checked had them, and those were exactly the title-only cases (`In the End`, `荷塘月色`, `平凡之路`, `Kissing Everywhere`, `東方之珠`). Flat search already gives a cheap hint: a `"<Artist> - Topic"` channel is a reliable artist. A `Release - Topic` channel is not.

**Last.fm:** an invalid key returns `HTTP 403` with `{"error": 10}`. `raise_for_status()` then raises `HTTPStatusError`, and its message includes the request URL with `api_key`. That message is logged at `lyrics_inference.py` (`logger.warning(... error=%s, exc)`), so the key leaks into logs. This confirms the point in the issue.

## Local parser defects (27 wrong)

1. **Hyphens are split without spaces.** `_SEPARATOR_NORMALIZE_RE` turns `Anne-Marie` into `Anne - Marie`, which produces artist `Marshmello & Anne`, title `Marie`. This breaks the issue's "preserve meaningful hyphens" criterion.
2. **`Title - Artist` order goes wrong** when the artist side carries `ft.` or noise: `Dark Horse - Katy Perry ft. Juicy J`, `Hotel California - Eagles (Karaoke Version)`, `Chandelier - Sia | Karaoke Version | KaraFun`.
3. **Noise is not stripped** unless it is wrapped in `()` at the end, so `【With Guide Melody】`, `KTV`, `(伴奏版)`, `Karaoke Male`, a trailing `KARAOKE`, `《》` and `「」` survive. Noise on the artist side then wins the split, for example `No Vocal` / `Karaoke Male` returned as the artist.
4. **CJK titles** with `《title》`, `〈〉` or `-` and no spaces (`鳳凰傳奇-荷塘月色(KTV)`) are not handled.

Fixing these would raise both the local-only result and every cascade, since the local fallback causes most cascade errors.

## Reproducing

The first-round harness scripts were run from the session scratchpad and are not committed (the end-to-end benchmark `scripts/lyrics_e2e_benchmark.py` is):
- `harness.py <dir> <provider…>` caches raw candidates.
- `score.py <dir>` prints the tables.
- `cascade.py <dir>` evaluates the cascades.

They can be promoted to `scripts/` if we want a repeatable benchmark.

## Local parser rebuild (`services/title_parser.py`)

The local parser was rebuilt to segment, classify, then orient artist/title from evidence, returning a confidence level. Results on the same 132 titles, now a committed regression fixture (`tests/fixtures/metadata_title_corpus.json`):

| Parser | Context | Correct | Wrong | Title only |
|---|---|---|---|---|
| Old `YouTubeTitleInferrer` | title only | 72 | 27 | 33 |
| Old, as the queue modal called it (channel sent as `artist`) | title + channel | 79 | 51 | 2 |
| New `parse_title` | title only | 95 | 12 | 25 |
| New | title + channel | 101 | 8 | 23 |
| New | title + channel + library artists | 112 | 4 | 16 |

"Library artists" are the 19 artist names in the sampled library's filenames.

Remaining errors with no context are mostly `Title - Artist` karaoke uploads with no textual clue about which side is the artist (`Enchanted - Taylor Swift (Karaoke)`). They come back as `medium` confidence. Ambiguous CJK titles separated only by a space (`朴树 平凡之路`) and bare titles come back as `low` confidence with no artist, rather than a guess. These two groups are what an online fallback should target.

pikaraoke's `regex_tidy` (both the `c406a10` copy in `lyrics/` and upstream `db4237`) only cleans to `"X - Y"`. It leaves the artist/title order to Last.fm, which uses a hardcoded shared key that faces the same Pro requirement. pikaraoke has no license file, so its ideas were reimplemented rather than its code copied.

## Online fallback (`services/metadata_resolver.py`)

### Provider re-test with parser queries

Each provider was queried with what the new parser produces: `"<artist> <title>"`, or just the title. The gate was the same as above. Results are on the 132 titles, provider alone:

| Provider | Old cleaner query: correct / wrong | Parser query: correct / wrong |
|---|---|---|
| LRCLIB | 93 / 3 | 116 / 3 |
| Deezer | 91 / 1 | 102 / 1 |
| YouTube Music | 106 / 1 | 113 / 4 |

Going online only for `low` confidence left 13–14 wrong results with no context. The ambiguous `Title - Artist` karaoke uploads parse as `medium`, so they never got checked. The resolver therefore checks both `medium` and `low`.

### Policy: race, gated, high-confidence short-circuit

Three strategies were compared:
- **Sequential** adds up every slow or failing provider's latency.
- **Wait for all** always pays the slowest provider's time.
- **The race** (chosen) queries every available provider at once. It takes the first strong match and cancels the rest. Weak matches wait for the rest within the 3 s budget.

Providers that are rate limited or cooling down are skipped, never waited on.

Accuracy is the same for all three on the recorded responses; only latency and call count differ. This is the offline replay, `tests/services/metadata_resolver.py`. The gate was tightened after the false positives seen in the re-test:
- reject an artist equal to the candidate's own title (the ytmusic "Beautiful Creatures" credit);
- reject `Artist - Title` inside a title field (LRCLIB "Taylor Swift - Enchanted");
- reject a title equal to the channel or a library artist (LRCLIB "In The End" / "Linkin Park");
- a weak match needs a duration within ±10 s, and a romanised upload cannot vouch for a CJK-credited result.

| Providers (recorded responses, race) | Title only: correct / wrong / title only | Title + channel + library | Calls (title only / full) |
|---|---|---|---|
| Local parser only | 95 / 12 / 25 | 112 / 4 / 16 | 0 / 0 |
| Deezer + LRCLIB (default) | **123 / 3 / 6** | **123 / 3 / 6** | 236 / 94 |
| Deezer + LRCLIB + YouTube Music (opt-in) | 127 / 2 / 3 | 127 / 2 / 3 | 354 / 141 |

The remaining errors:
- a 3-part live title the parser misreads (`The Eagles - Hell Freezes Over 1994 - Hotel California`);
- a Vietnamese cover title;
- Deezer's 刘芳 cover of 月亮惹的祸, which is a weak match with a matching duration.

YouTube Music adds 4 correct results now that its false positives are gated out. It stays opt-in because `ytmusicapi` is an unofficial scraper. The package itself is installed by default: it adds about 620 KB, and its only dependency, `requests`, was already required.

### Rate limits

| Provider | Published limit | Client limit |
|---|---|---|
| LRCLIB | ~45/min generic, ~90/min with an identifying `User-Agent`, higher with a registered app key. 429 includes `Retry-After`, which must be honoured | 1 req/s, burst 4, shared by metadata and lyrics lookups, 10-min query cache |
| Deezer | 50 requests / 5 s; quota errors come as HTTP 200 with `error.code = 4` | 8 req/s; quota error → 5 s cooldown |
| Last.fm | ~5 req/s guidance | 4 req/s; error 10/26 → 1 h cooldown |
| YouTube Music | unpublished | 2 req/s |

### Proxy

The lyrics and metadata requests use `YTDLP_PROXY_URL`. Before this change, a SOCKS proxy made every lyrics request fail with `ImportError`, because httpx needs `socksio`; that error isn't an `httpx.HTTPError`, so the providers didn't catch it. `httpx[socks]` is now a dependency.

httpx accepts `http`, `https`, `socks5` and `socks5h`. `socks4`/`socks4a`, which only yt-dlp supports, fall back to a direct connection with a one-time warning. This was checked against a local listener: HTTP proxies receive `CONNECT host:443`, and SOCKS5 proxies receive the SOCKS5 greeting.

### End-to-end: correct lyrics (`scripts/lyrics_e2e_benchmark.py`, 2026-11-28)

Each title went through inference and then the real lyrics providers (Musixmatch, NetEase, LRCLIB) on the same 132 uploads, with channel and library artists as evidence. `legacy` is the inferrer from before the rebuild, called the way the queue modal called it: the channel was sent as the artist, and real Last.fm was used for every title.

| Strategy | Correct lyrics | Wrong lyrics | None | Total p50 / p95 ms | Metadata calls |
|---|---|---|---|---|---|
| local parser only | 115 | 11 | 6 | 488 / 3859 | 0 |
| legacy (old parser + Last.fm) | 112 | 9 | 11 | 657 / 5462 | 132 |
| **race (default)** | **124** | **3** | 5 | 505 / 3862 | 141 |

Total time is inference plus lyrics lookup. An earlier run that also included `wait_all`, `sequential` and `race_swap` (before the two fixes below) gave:
- all three online strategies the same 124 correct lyrics;
- `wait_all` and `sequential` slower at p50, because `wait_all` waits for the slowest provider and `sequential` adds up each provider's time;
- `race_swap` (retrying the lyrics lookup with artist and title swapped) gained nothing and added one wrong result.

So the race stays the default and swap-retry was not adopted.

That run also surfaced two bugs, both fixed:
- a hyphenated name split into artist and title passed the gate (LRCLIB entry `Marshmello & Anne` / `Marie`);
- the LRCLIB lyrics provider returned the best of an unrelated result set, i.e. another song by an artist that matched the query keywords. It now requires the entry title to fold-match the requested title.

Remaining race misses:
- parser errors: the 3-part live title, and `腳步 / 泥娃娃`;
- covers chosen by NetEase on title-only lookups: 东方之珠, and the Vietnamese title;
- lyrics not available for the Hindi and Clay Music uploads.

### Real library songs, and review fixes

**Sample.** 20 random library songs (10 English, 10 Chinese) were searched on YouTube the way the app does, giving 93 uploads. The judge accepts the filename's two parts in either order.

| Strategy | Correct lyrics | Wrong | None | Total p50 / p95 ms |
|---|---|---|---|---|
| legacy with real Last.fm (before the cut-off) | 74 | 8 | 11 | 970 / 6180 |
| race with Last.fm joining the race | 83 | 6 | 4 | 825 / 4222 |
| local parser only, no key | 65 | 20 | 8 | 526 / 5393 |
| legacy with no key (what users get after 2026-12-01 without this change) | 46 | 18 | 29 | 3871 / 6121 |
| **race with no key (Deezer + LRCLIB)** | **77** | 9 | 7 | 605 / 4728 |

At least five of race's "wrong" rows are alias artefacts, not wrong lyrics: Musixmatch credits 蔡依林 as `JOLIN`, 刘德华 as `Andy Lau` and 朴树 as `Shu Pu`. The rest are:
- NetEase covers chosen on title-only lookups;
- weak title-only Deezer matches;
- parser misreads of compilation or concert titles.

**Independent review (Codex).** It found the following, all fixed with regression tests:
- **The gate matched substrings of folded text.** `Wonder` by Oasis passed for `Wonderwall`. Latin titles and artists now match on word boundaries; CJK keeps substring matching.
- **Version suffixes were cleaned too late.** `Hotel California - 2013 Remaster` was rejected as a mis-tagged entry because the ` - ` check ran before the suffix was removed.
- **LRCLIB lyrics returned another artist's song with the same title** (`Adele / Hello` got Lionel Richie). Entries credited to a different same-script artist are now rejected. Names in different scripts, such as 周杰倫 and Jay Chou, are still allowed.
- **LRCLIB rows without lyrics could stop the search early.** They are now skipped before scoring.
- **A waiting LRCLIB search could be sent during another caller's `Retry-After`.** Searches are now serialised, one in flight, as LRCLIB asks. Cache and cooldown are re-checked after waiting, and `Retry-After` is honoured in full up to 24 h; the cap was 1 h.
- **The resolver had two gaps.** A gate exception could escape the race, and cleanup after cancellation could overrun the budget. Gate failures are now contained per provider, and cleanup is bounded to 50 ms.
- **The YouTube Music provider ignored the proxy.** It now uses an HTTP(S) `YTDLP_PROXY_URL`. A cancelled ytmusic call still finishes its request in a worker thread; its result is discarded.
- **The debug CLI logged at INFO**, which let httpx print request URLs containing `api_key` / `usertoken`. httpx logging is now kept at WARNING there, as it already was in the app.
