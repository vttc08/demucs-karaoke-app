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

The harness scripts were run from the session scratchpad and are not committed:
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
