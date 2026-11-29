"""CLI to validate YouTube title -> (title, artist) inference behavior."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.lyrics_service import LyricsService
from services.title_parser import parse_title


def _load_sample_titles() -> list[str]:
    """Load sample titles from research fixtures."""
    from lyrics.karaoke_titles import titles

    return [str(title).strip() for title in titles if str(title).strip()]


async def _infer_batch(
    service: LyricsService,
    titles: Iterable[str],
    artist_hint: str | None = None,
    channel: str | None = None,
    duration: int | None = None,
) -> list[dict[str, str | None]]:
    rows: list[dict[str, str | None]] = []
    extra: dict[str, object] = {}
    if channel:
        extra["channel"] = channel
    if duration:
        extra["duration"] = duration
    detailed = getattr(getattr(service, "metadata_inferrer", None), "infer_detailed", None)
    for original in titles:
        trace = None
        if detailed is not None:
            inferred, _parsed, trace = await detailed(original, artist=artist_hint, **extra)
        else:
            inferred = await service.infer_song_metadata(title=original, artist=artist_hint, **extra)
        row: dict[str, str | None] = {
            "original": original,
            "inferred_title": inferred.title,
            "inferred_artist": inferred.artist,
            "source": inferred.source,
        }
        if trace is not None:
            row["online"] = trace.summary()
        rows.append(row)
    return rows


def _library_artists() -> Iterable[str]:
    from services.known_artists import known_artists

    return known_artists.get()


def _explain_rows(
    rows: list[dict[str, str | None]],
    channel: str | None,
    artist_hint: str | None,
    known_artists: Iterable[str] | None = None,
) -> None:
    """Add the local parser's confidence and evidence reasons to each row."""
    artists = list(_library_artists() if known_artists is None else known_artists)
    for row in rows:
        parsed = parse_title(
            row["original"] or "", channel=channel, artist_hint=artist_hint, known_artists=artists
        )
        row["confidence"] = parsed.confidence
        row["reasons"] = ",".join(parsed.reasons)


def _print_compact(rows: list[dict[str, str | None]]) -> None:
    for row in rows:
        inferred_title = (row["inferred_title"] or "").strip()
        inferred_artist = (row["inferred_artist"] or "").strip()
        if inferred_title and inferred_artist:
            metadata = f"{inferred_title} - {inferred_artist}"
        elif inferred_title:
            metadata = inferred_title
        elif inferred_artist:
            metadata = inferred_artist
        else:
            metadata = "None"
        print(f"Parsing title: {row['original']}")
        print(f"Metadata: {metadata}")
        if row.get("confidence"):
            print(f"Confidence: {row['confidence']}")
            print(f"Reasons: {row.get('reasons') or '-'}")
        if row.get("online"):
            print(f"Online: {row['online']}")
        print(f"Source: {row['source'] or 'unknown'}\n")


async def _run_interactive(service: LyricsService) -> None:
    print("Interactive mode: enter a YouTube title (empty line to quit).")
    while True:
        raw = input("> ").strip()
        if not raw:
            break
        artist_hint = input("artist hint (optional): ").strip() or None
        channel = input("channel (optional): ").strip() or None
        rows = await _infer_batch(service, [raw], artist_hint=artist_hint, channel=channel)
        _explain_rows(rows, channel=channel, artist_hint=artist_hint)
        _print_compact(rows)


def _apply_online_flag(offline: bool) -> None:
    if offline:
        from config import settings

        settings.metadata_inference_online = False


async def _main_async(args: argparse.Namespace) -> int:
    _apply_online_flag(getattr(args, "offline", False))
    service = LyricsService()
    user_titles = [title.strip() for title in args.title if title.strip()]
    sample_titles = _load_sample_titles() if args.samples else []

    merged: list[str] = []
    seen = set()
    for title in [*sample_titles, *user_titles]:
        if title in seen:
            continue
        seen.add(title)
        merged.append(title)

    if merged:
        rows = await _infer_batch(
            service, merged, artist_hint=args.artist, channel=args.channel, duration=getattr(args, "duration", None)
        )
        _explain_rows(rows, channel=args.channel, artist_hint=args.artist)
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            _print_compact(rows)

    if args.interactive:
        await _run_interactive(service)

    if not merged and not args.interactive:
        print("No titles to infer. Use --samples, --title, or --interactive.")
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate title/artist inference using production lyrics service logic.",
    )
    parser.add_argument(
        "--samples",
        action="store_true",
        help="Run inference against lyrics.karaoke_titles.titles sample inputs.",
    )
    parser.add_argument(
        "--title",
        action="append",
        default=[],
        help="Add a custom title to infer (repeatable).",
    )
    parser.add_argument(
        "--artist",
        default=None,
        help="Optional artist hint applied to non-interactive inputs.",
    )
    parser.add_argument(
        "--channel",
        default=None,
        help="Optional YouTube channel (evidence only) applied to non-interactive inputs.",
    )
    parser.add_argument(
        "--duration",
        type=int,
        default=None,
        help="Optional video duration in seconds (evidence only) applied to non-interactive inputs.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Skip online metadata providers (local parser only).",
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="Start an interactive prompt for manual title inference tests.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print non-interactive inference output as JSON.",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return asyncio.run(_main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
