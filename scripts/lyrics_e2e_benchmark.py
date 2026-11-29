"""End-to-end benchmark: YouTube title -> metadata inference -> lyrics lookup.

Measures what users see (the right lyrics, and how fast), not just metadata.
Each item runs through several inference strategies; the inferred
(title, artist) is passed to the real ``LyricsService`` providers configured
in ``.env`` (Musixmatch token, NetEase, LRCLIB, Last.fm key if set). Secrets are
never printed.

Strategies:
  local        local title parser only (no metadata network calls)
  legacy       inferrer from d47d596 (pre-rebuild) as production called it: the
               queue modal sent the channel as ``artist``; Last.fm for every
               title when LASTFM_API_KEY is set
  race         new default: local parse, online race for medium/low confidence
  wait_all     like race but waits for every provider
  sequential   providers one at a time in priority order
  race_swap    race, then retry the lyrics lookup with artist/title swapped
               when nothing is found

Inputs:
  --corpus tests/fixtures/metadata_title_corpus.json   (hand-labelled uploads)
  --sample < lines                                     ("Artist - Title" or "Title - Artist"
                                                        library filenames, one per line)

Examples (from the repo root):
  uv run python scripts/lyrics_e2e_benchmark.py --corpus tests/fixtures/metadata_title_corpus.json --limit 40
  ssh <media-host> 'ls <music-dir>/English | shuf -n 10' > /tmp/songs.txt
  ssh <media-host> 'ls <music-dir>/Chinese | shuf -n 10' >> /tmp/songs.txt
  uv run python scripts/lyrics_e2e_benchmark.py --sample < /tmp/songs.txt --show-wrong

Lyrics results are cached per (title, artist) for the run and in --cache-dir,
so strategies that infer the same metadata share one lyrics lookup and reruns
only repeat metadata calls.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import json
import logging
import re
import statistics
import subprocess
import sys
import time
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402
from services.lyrics_inference import YouTubeTitleInferrer  # noqa: E402
from services.lyrics_service import LyricsService  # noqa: E402
from services.lyrics_types import InferredSong, LyricsPayload  # noqa: E402
from services.metadata_resolver import RACE, SEQUENTIAL, WAIT_ALL, MetadataResolver, build_query  # noqa: E402
from services.title_parser import _pinyin_key, fold_key, parse_title  # noqa: E402

STRATEGIES = ("local", "legacy", "race", "wait_all", "sequential", "race_swap")
DEFAULT_STRATEGIES = ("local", "legacy", "race", "race_swap")
LEGACY_REVISION = "d47d596"
_CJK_RE = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
_AUDIO_EXT_RE = re.compile(r"\.(mp3|flac|m4a|wav|ogg|opus|aac|mp4|mkv|webm)$", re.IGNORECASE)


@dataclass
class Item:
    title: str
    channel: Optional[str]
    duration: Optional[int]
    artists: list[str]
    titles: list[str]
    # Sample items: the two filename parts, in unknown order.
    pair: Optional[tuple[str, str]] = None


@dataclass
class Outcome:
    strategy: str
    item: Item
    inferred: InferredSong
    verdict: str
    matched: tuple[str, str]
    provider: str
    infer_ms: int
    lyrics_ms: int
    metadata_calls: int
    lyrics_lookups: int


@dataclass
class LyricsCache:
    path: Optional[Path]
    entries: dict[str, dict[str, Any]] = field(default_factory=dict)

    def load(self) -> None:
        if self.path and self.path.exists():
            self.entries = json.loads(self.path.read_text(encoding="utf-8"))

    def save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.entries, ensure_ascii=False), encoding="utf-8")


# --------------------------------------------------------------------------- judging
def _fold(text: Optional[str]) -> str:
    return fold_key(text or "")


def _matches(value: Optional[str], aliases: list[str]) -> bool:
    folded = _fold(value)
    if not folded:
        return False
    pinyin = fold_key(_pinyin_key(value or "")) if _CJK_RE.search(value or "") else ""
    for alias in aliases:
        key = _fold(alias)
        if not key:
            continue
        if key in folded or folded in key or (pinyin and (pinyin == key or key in pinyin)):
            return True
    return False


def _artist_matches(value: Optional[str], aliases: list[str]) -> bool:
    if not value:
        return False
    parts = [value, *re.split(r"\s*(?:,|&|/|、| and | x |feat\.?|ft\.?)\s*", value)]
    return any(len(_fold(part)) > 1 and _matches(part, aliases) for part in parts)


def judge(item: Item, matched_title: str, matched_artist: str) -> str:
    if not matched_title:
        return "none"
    if item.pair:
        first, second = item.pair
        for title_part, artist_part in ((first, second), (second, first)):
            if _matches(matched_title, [title_part]) and _artist_matches(matched_artist, [artist_part]):
                return "correct"
        return "wrong"
    if _matches(matched_title, item.titles) and (not item.artists or _artist_matches(matched_artist, item.artists)):
        return "correct"
    return "wrong"


def matched_song(payload: LyricsPayload) -> tuple[str, str]:
    details = payload.provider_details or {}
    if payload.provider == "lrclib" and details.get("matched_title"):
        return str(details.get("matched_title") or ""), str(details.get("matched_artist") or "")
    song = payload.inferred_song
    return song.title or "", song.artist or ""


# --------------------------------------------------------------------------- inputs
def load_corpus(path: Path) -> list[Item]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [
        Item(
            title=row["title"],
            channel=row.get("channel"),
            duration=row.get("duration"),
            artists=list(row.get("artists") or []),
            titles=list(row.get("titles") or []),
        )
        for row in data["items"]
    ]


def _clean_part(part: str) -> str:
    """Drop a romanised suffix after CJK text ("张学友 Yi Qian ..." -> "张学友")."""
    part = part.strip()
    if _CJK_RE.search(part):
        match = re.match(rf"^(.*[㐀-䶿一-鿿豈-﫿])", part)
        if match:
            return match.group(1).strip()
    return part


def parse_filename(line: str) -> Optional[tuple[str, str]]:
    stem = _AUDIO_EXT_RE.sub("", line.strip())
    parts = [part for part in re.split(r"\s+-\s+", stem, maxsplit=1) if part.strip()]
    if len(parts) != 2:
        return None
    return _clean_part(parts[0]), _clean_part(parts[1])


def _ytdlp_search(query: str, limit: int, cache_dir: Optional[Path]) -> list[dict[str, Any]]:
    cache_file = None
    if cache_dir:
        cache_file = cache_dir / "ytdlp" / (hashlib.sha1(f"{limit}:{query}".encode()).hexdigest() + ".json")
        if cache_file.exists():
            return json.loads(cache_file.read_text(encoding="utf-8"))
    cmd = [
        settings.ytdlp_path,
        f"ytsearch{limit}:{query}",
        "--flat-playlist",
        "--dump-single-json",
        "--no-warnings",
    ]
    if settings.ytdlp_proxy_url.strip():
        cmd += ["--proxy", settings.ytdlp_proxy_url.strip()]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        print(f"  yt-dlp search failed for {query!r}", file=sys.stderr)
        return []
    entries = []
    for entry in (json.loads(result.stdout).get("entries") or []):
        duration = entry.get("duration")
        entries.append(
            {
                "title": entry.get("title") or "",
                "channel": entry.get("channel") or entry.get("uploader") or "",
                "duration": int(duration) if isinstance(duration, (int, float)) else None,
            }
        )
    if cache_file:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    return entries


def load_sample(lines: list[str], per_query: int, cache_dir: Optional[Path]) -> list[Item]:
    items: list[Item] = []
    seen: set[str] = set()
    for line in lines:
        pair = parse_filename(line)
        if not pair:
            print(f"  skipped (no 'A - B'): {line.strip()!r}", file=sys.stderr)
            continue
        first, second = pair
        for query in (f"{first} {second}", f"{first} {second} karaoke"):
            for entry in _ytdlp_search(query, per_query, cache_dir):
                upload = entry["title"]
                # Keep uploads that are about this song: one part must be in the title.
                if not any(_fold(part) and _fold(part) in _fold(upload) for part in pair):
                    continue
                if upload in seen:
                    continue
                seen.add(upload)
                items.append(
                    Item(upload, entry["channel"] or None, entry["duration"], [], [], pair=(first, second))
                )
    return items


# --------------------------------------------------------------------------- strategies
def load_legacy_inferrer_class():
    source = subprocess.run(
        ["git", "show", f"{LEGACY_REVISION}:services/lyrics_inference.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    # The legacy module logs Last.fm failures with the request URL (api_key included).
    logging.getLogger("legacy_lyrics_inference").disabled = True
    module = types.ModuleType("legacy_lyrics_inference")
    module.__file__ = f"<{LEGACY_REVISION}:services/lyrics_inference.py>"
    exec(compile(source, module.__file__, "exec"), module.__dict__)  # noqa: S102 - trusted repo history
    return module.YouTubeTitleInferrer


class Runner:
    def __init__(self, cache: LyricsCache, known_artists: tuple[str, ...]):
        self.service = LyricsService(providers=LyricsService._build_default_providers())
        self.cache = cache
        self.known = known_artists
        self.legacy_cls = load_legacy_inferrer_class()
        self.lyrics_lookups = 0

    def inferrer(self, strategy: str) -> Any:
        if strategy == "legacy":
            return self.legacy_cls(lastfm_api_key=settings.lastfm_api_key)
        resolver_strategy = {"wait_all": WAIT_ALL, "sequential": SEQUENTIAL}.get(strategy, RACE)
        return YouTubeTitleInferrer(
            known_artists_provider=lambda: self.known,
            resolver=MetadataResolver(strategy=resolver_strategy),
            online=strategy != "local",
        )

    async def lyrics(self, title: str, artist: Optional[str]) -> dict[str, Any]:
        key = f"{title}␟{artist or ''}"
        if key in self.cache.entries:
            return {**self.cache.entries[key], "cached": True}
        started = time.monotonic()
        payload = await self.service.resolve_lyrics(title=title, artist=artist, infer=False)
        elapsed = int((time.monotonic() - started) * 1000)
        self.lyrics_lookups += 1
        if payload is None:
            entry = {"provider": "", "title": "", "artist": "", "ms": elapsed}
        else:
            matched_title, matched_artist = matched_song(payload)
            entry = {"provider": payload.provider, "title": matched_title, "artist": matched_artist, "ms": elapsed}
        self.cache.entries[key] = entry
        self.cache.save()
        return {**entry, "cached": False}

    async def run(self, strategy: str, item: Item) -> Outcome:
        inferrer = self.inferrer(strategy)
        started = time.monotonic()
        metadata_calls = 0
        if strategy == "legacy":
            # As the pre-rebuild queue modal called it: channel passed as the artist.
            inferred = await inferrer.infer(item.title, artist=item.channel or None)
            metadata_calls = 1 if settings.lastfm_api_key.strip() else 0
        else:
            inferred, _parsed, trace = await inferrer.infer_detailed(
                item.title, channel=item.channel, duration=item.duration
            )
            metadata_calls = len(trace.tried) if trace else 0
        infer_ms = int((time.monotonic() - started) * 1000)

        lookups = 0
        result = await self.lyrics(inferred.title, inferred.artist)
        lookups += 0 if result["cached"] else 1
        lyrics_ms = result["ms"]
        if strategy == "race_swap" and not result["title"] and inferred.artist:
            swapped = await self.lyrics(inferred.artist, inferred.title)
            lookups += 0 if swapped["cached"] else 1
            lyrics_ms += swapped["ms"]
            if swapped["title"]:
                result = swapped
        verdict = judge(item, result["title"], result["artist"])
        return Outcome(
            strategy,
            item,
            inferred,
            verdict,
            (result["title"], result["artist"]),
            result["provider"],
            infer_ms,
            lyrics_ms,
            metadata_calls,
            lookups,
        )


def _pct(values: list[int], q: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))]


def print_report(outcomes: list[Outcome], strategies: list[str], show_wrong: bool) -> None:
    print("\n| Strategy | Correct lyrics | Wrong lyrics | None | Infer p50/p95 ms | Total p50/p95 ms | Metadata calls | Lyrics lookups |")
    print("|---|---|---|---|---|---|---|---|")
    for strategy in strategies:
        rows = [row for row in outcomes if row.strategy == strategy]
        counts = {key: sum(row.verdict == key for row in rows) for key in ("correct", "wrong", "none")}
        infer = [row.infer_ms for row in rows]
        total = [row.infer_ms + row.lyrics_ms for row in rows]
        print(
            f"| {strategy} | {counts['correct']} | {counts['wrong']} | {counts['none']} | "
            f"{_pct(infer, .5)}/{_pct(infer, .95)} | {_pct(total, .5)}/{_pct(total, .95)} | "
            f"{sum(row.metadata_calls for row in rows)} | {sum(row.lyrics_lookups for row in rows)} |"
        )
    if show_wrong:
        for strategy in strategies:
            bad = [row for row in outcomes if row.strategy == strategy and row.verdict != "correct"]
            if not bad:
                continue
            print(f"\n{strategy}: not correct ({len(bad)})")
            for row in bad:
                expected = " / ".join(row.item.pair) if row.item.pair else f"{row.item.artists[:1]} {row.item.titles[:1]}"
                print(
                    f"  [{row.verdict}] {row.item.title[:70]!r} ch={row.item.channel!r}\n"
                    f"      inferred={row.inferred.artist!r} / {row.inferred.title!r} ({row.inferred.source})"
                    f" -> {row.provider or '-'}: {row.matched[1]!r} / {row.matched[0]!r}; expected {expected}"
                )


# --------------------------------------------------------------------------- fixture recording
async def record_providers(corpus_path: Path, out_path: Path) -> None:
    """Re-record tests/fixtures/metadata_provider_responses.json from live providers."""
    from services.metadata_providers import (
        DeezerMetadataProvider,
        LrclibMetadataProvider,
        YTMusicMetadataProvider,
    )

    data = json.loads(corpus_path.read_text(encoding="utf-8"))
    queries: list[str] = []
    for row in data["items"]:
        for kwargs in ({}, {"channel": row.get("channel"), "known_artists": data["library_artists"]}):
            parsed = parse_title(row["title"], **kwargs)
            query = build_query(parsed, row["title"])
            if query not in queries:
                queries.append(query)
    providers = {"deezer": DeezerMetadataProvider(), "lrclib": LrclibMetadataProvider()}
    if importlib.util.find_spec("ytmusicapi"):
        settings.metadata_provider_ytmusic_enabled = True
        providers["ytmusic"] = YTMusicMetadataProvider()
    recorded: dict[str, dict[str, list]] = {name: {} for name in providers}
    for query in queries:
        for name, provider in providers.items():
            while provider.unavailable_reason(query) == "rate_limit":
                await asyncio.sleep(0.25)
            try:
                candidates = await provider.lookup(query)
            except Exception as exc:  # noqa: BLE001 - report and continue recording
                print(f"  {name} failed ({type(exc).__name__}) for query_length={len(query)}", file=sys.stderr)
                continue
            recorded[name][query] = [[c.title, c.artist, c.duration] for c in candidates]
    out = {
        "description": (
            f"Recorded search responses ({time.strftime('%Y-%m-%d')}) for the queries services.title_parser "
            "produces on tests/fixtures/metadata_title_corpus.json, in title-only and channel+library "
            "contexts. Trimmed to title/artist/duration. Re-record with "
            "scripts/lyrics_e2e_benchmark.py --record-providers if the parser's queries change."
        ),
        "providers": recorded,
    }
    out_path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Recorded {len(queries)} queries for {', '.join(providers)} -> {out_path}")


# --------------------------------------------------------------------------- main
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--corpus", type=Path, help="Labelled corpus JSON (tests/fixtures/metadata_title_corpus.json).")
    source.add_argument("--sample", action="store_true", help="Read library filenames from stdin and search YouTube.")
    source.add_argument("--record-providers", type=Path, metavar="OUT", help="Re-record the provider fixture to OUT.")
    parser.add_argument("--strategies", default=",".join(DEFAULT_STRATEGIES), help=f"Comma list from {', '.join(STRATEGIES)}.")
    parser.add_argument("--limit", type=int, default=0, help="Only the first N items.")
    parser.add_argument("--per-query", type=int, default=3, help="YouTube results per search in --sample mode.")
    parser.add_argument("--no-library", action="store_true", help="Do not use the corpus/library artists as evidence.")
    parser.add_argument("--cache-dir", type=Path, default=ROOT / ".cache" / "lyrics-benchmark")
    parser.add_argument("--pause", type=float, default=0.5, help="Seconds between items (rate-limit courtesy).")
    parser.add_argument("--show-wrong", action="store_true", help="List items whose lyrics were not correct.")
    parser.add_argument("--json-out", type=Path, help="Write per-item outcomes as JSON.")
    return parser


async def main_async(args: argparse.Namespace) -> int:
    if args.record_providers:
        await record_providers(ROOT / "tests" / "fixtures" / "metadata_title_corpus.json", args.record_providers)
        return 0

    strategies = [name.strip() for name in args.strategies.split(",") if name.strip()]
    unknown = sorted(set(strategies) - set(STRATEGIES))
    if unknown:
        print(f"Unknown strategies: {', '.join(unknown)}", file=sys.stderr)
        return 2

    known: tuple[str, ...] = ()
    if args.corpus:
        items = load_corpus(args.corpus)
        if not args.no_library:
            known = tuple(json.loads(args.corpus.read_text(encoding="utf-8")).get("library_artists") or ())
    else:
        lines = [line for line in sys.stdin.read().splitlines() if line.strip()]
        items = load_sample(lines, args.per_query, args.cache_dir)
        if not args.no_library:
            from services.known_artists import known_artists

            known = tuple(known_artists.get())
    if args.limit:
        items = items[: args.limit]

    cache = LyricsCache(args.cache_dir / "lyrics.json" if args.cache_dir else None)
    cache.load()
    runner = Runner(cache, known)
    providers = ", ".join(provider.name for provider in runner.service.providers) or "none"
    print(
        f"Items: {len(items)} | strategies: {', '.join(strategies)} | lyrics providers: {providers} | "
        f"Last.fm key configured: {bool(settings.lastfm_api_key.strip())} | "
        f"library artists: {len(known)}"
    )

    outcomes: list[Outcome] = []
    for index, item in enumerate(items, start=1):
        for strategy in strategies:
            outcomes.append(await runner.run(strategy, item))
        verdicts = " ".join(f"{row.strategy}={row.verdict}" for row in outcomes[-len(strategies):])
        print(f"[{index}/{len(items)}] {item.title[:60]!r} {verdicts}", flush=True)
        await asyncio.sleep(args.pause)

    print_report(outcomes, strategies, args.show_wrong)
    print(f"\nUnique lyrics lookups this run: {runner.lyrics_lookups} (cache: {cache.path})")
    if args.json_out:
        args.json_out.write_text(
            json.dumps(
                [
                    {
                        "strategy": row.strategy,
                        "upload": row.item.title,
                        "channel": row.item.channel,
                        "verdict": row.verdict,
                        "inferred": [row.inferred.artist, row.inferred.title, row.inferred.source],
                        "lyrics": [row.provider, row.matched[1], row.matched[0]],
                        "infer_ms": row.infer_ms,
                        "lyrics_ms": row.lyrics_ms,
                    }
                    for row in outcomes
                ],
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
    return 0


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    return asyncio.run(main_async(build_parser().parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
