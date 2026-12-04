"""CLI for stepwise lyrics debugging on mobile terminals."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.lyrics_service import LyricsService
from services.title_parser import parse_title

from scripts.lyrics_inference_cli import _load_sample_titles

PREVIEW_LINE_LIMIT = 4


def _format_artist_title(title: str, artist: str | None) -> str:
    if artist:
        return f"{title} - {artist}"
    return title


def _preview_lines(lyrics: str, is_synced: bool, limit: int = PREVIEW_LINE_LIMIT) -> list[str]:
    if is_synced:
        lines = [line.rstrip() for line in lyrics.splitlines() if line.strip()]
    else:
        lines = [line.strip() for line in lyrics.splitlines() if line.strip()]
    return lines[:limit]


def _format_provider_details(provider_details: dict[str, object] | None) -> list[str]:
    if not provider_details:
        return []
    details: list[str] = []
    preferred_keys = (
        "song_id",
        "song_title",
        "song_artist",
        "lrclib_id",
        "matched_title",
        "matched_artist",
        "selected_query",
        "selected_score",
        "candidate_count",
    )
    for key in preferred_keys:
        value = provider_details.get(key)
        if value is None or value == "":
            continue
        if isinstance(value, (list, tuple)):
            formatted = ", ".join(str(item) for item in value[:6])
        elif isinstance(value, dict):
            formatted = json.dumps(value, ensure_ascii=False, sort_keys=True)
        else:
            formatted = str(value)
        label = key.replace("_", " ")
        details.append(f"{label}: {formatted}")

    if "queries_tried" in provider_details and provider_details["queries_tried"]:
        queries = provider_details["queries_tried"]
        if isinstance(queries, (list, tuple)):
            details.append("queries tried:")
            for query in queries[:8]:
                details.append(f"  - {query}")
    return details


async def _debug_title(
    service: LyricsService,
    raw_title: str,
    *,
    artist_hint: str | None = None,
    channel: str | None = None,
    duration: int | None = None,
    printer: Callable[[str], None] = print,
) -> None:
    printer("")
    printer(f"Input title: {raw_title}")
    if artist_hint:
        printer(f"Artist hint: {artist_hint}")
    if channel:
        printer(f"Channel: {channel}")

    extra: dict[str, object] = {}
    if channel:
        extra["channel"] = channel
    if duration:
        extra["duration"] = duration
    detailed = getattr(getattr(service, "metadata_inferrer", None), "infer_detailed", None)
    trace = None
    if detailed is not None:
        inferred, parsed, trace = await detailed(raw_title, artist=artist_hint, **extra)
    else:
        parsed = None
        inferred = await service.infer_song_metadata(title=raw_title, artist=artist_hint, **extra)
    if parsed is None:
        parsed = parse_title(raw_title, channel=channel, artist_hint=artist_hint)
    printer(f"Parser confidence: {parsed.confidence} ({', '.join(parsed.reasons) or '-'})")
    if trace is not None:
        printer(f"Online lookup: {trace.summary()}")
    printer(f"Inferred metadata: {_format_artist_title(inferred.title, inferred.artist)}")
    printer(f"Inference source: {inferred.source}")
    printer(f"Provider query title: {inferred.title}")
    printer(f"Provider query artist: {inferred.artist or '(none)'}")

    try:
        # Reuse the inference above instead of inferring (and calling providers) again.
        payload = await service.resolve_lyrics(
            title=inferred.title,
            artist=inferred.artist,
            infer=False,
        )
    except Exception as exc:  # pragma: no cover - user-facing debug output
        printer(f"Lyrics fetch error: {exc.__class__.__name__}: {exc}")
        return

    if payload is None:
        printer("Provider: none")
        printer("Lyrics: not found")
        return

    printer(f"Provider: {payload.provider} ({'synced' if payload.is_synced else 'plain'})")
    if payload.provider_score is not None:
        printer(f"Provider score: {payload.provider_score}")
    printer(f"Resolved metadata: {_format_artist_title(payload.inferred_song.title, payload.inferred_song.artist)}")
    for line in _format_provider_details(payload.provider_details):
        printer(line)
    printer("Lyrics preview:")
    preview_limit = 8 if payload.is_synced else 6
    for line in _preview_lines(payload.lyrics, payload.is_synced, limit=preview_limit):
        printer(f"  {line}")


async def _run_menu(
    service: LyricsService,
    sample_titles: list[str],
    *,
    input_fn: Callable[[str], str] = input,
    printer: Callable[[str], None] = print,
    channel: str | None = None,
) -> None:
    while True:
        printer("")
        printer("Lyrics debug menu")
        for index, title in enumerate(sample_titles, start=1):
            printer(f"{index:>2}. {title}")
        printer(" m. enter a new YouTube title")
        printer(" q. quit")

        choice = input_fn("Select a number, m, or q: ").strip()
        if not choice:
            continue
        lowered = choice.lower()
        if lowered in {"q", "quit", "exit"}:
            printer("Exiting.")
            return
        if lowered == "m":
            raw_title = input_fn("YouTube title: ").strip()
            if not raw_title:
                printer("No title entered.")
                continue
            artist_hint = input_fn("Artist hint (optional): ").strip() or None
            await _debug_title(service, raw_title, artist_hint=artist_hint, channel=channel, printer=printer)
            continue
        if choice.isdigit():
            index = int(choice) - 1
            if not 0 <= index < len(sample_titles):
                printer("Invalid sample number.")
                continue
            await _debug_title(service, sample_titles[index], channel=channel, printer=printer)
            continue

        printer("Invalid choice. Enter a number, m, or q.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Step through karaoke sample titles and debug lyrics provider lookups.",
    )
    parser.add_argument(
        "--channel",
        default=None,
        help="Optional YouTube channel (evidence only) applied to every title in this session.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Skip online metadata providers (local parser only).",
    )
    return parser


async def _main_async(channel: str | None = None) -> int:
    service = LyricsService()
    sample_titles = _load_sample_titles()
    if not sample_titles:
        print("No sample titles available.")
        return 1

    plan = service.build_provider_plan()
    primary = plan.primary.name if plan.primary else "(none)"
    fallbacks = ", ".join(
        f"{entry.name}{' (custom)' if entry.is_custom else ''}" for entry in plan.fallbacks
    )
    print(f"Primary provider: {primary}")
    print(f"Fallback providers: {fallbacks or '(none)'}")
    await _run_menu(service, sample_titles, channel=channel)
    return 0


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    # httpx logs full request URLs at INFO, including Last.fm api_key / Musixmatch usertoken.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    args = build_parser().parse_args()
    if args.offline:
        from config import settings

        settings.metadata_inference_online = False
    return asyncio.run(_main_async(channel=args.channel))


if __name__ == "__main__":
    raise SystemExit(main())
