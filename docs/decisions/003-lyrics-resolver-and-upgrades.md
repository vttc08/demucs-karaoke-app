# ADR-003: Configurable lyrics resolver, bounded fallbacks, and pluggable upgrades

## Status

Accepted. Supersedes the resolution-order and module-layout parts of ADR-001.

## Context

All built-in providers lived in one `lyrics_providers.py`, Musixmatch was
hard-wired as the first provider, and every other provider (including any
number of custom ones) ran at once with no timeout. The ISRC → TTML upgrade
could only happen inside Musixmatch, and LRCLIB's word-synced Lyricsfile
(YAML, [spec](https://github.com/tranxuanthang/lyricsfile/blob/main/SPECIFICATION.md))
had no place to go. Musixmatch keeps changing its API (GitHub issue #5), so
users need to be able to replace one provider without touching the app.

## Decision

- **One module per built-in provider** under `services/lyrics_providers/`.
  Provider code (constants, headers, tokens, queries, scoring) moved verbatim;
  the package re-exports the old names so `services.lyrics_providers` imports
  keep working.
- **Provider plan** (`lyrics_provider_config.py`): built-in and custom
  providers merged with the persisted `lyrics_provider_order` (JSON list of
  `{name, enabled}`) and `lyrics_provider_primary`. Missing names are appended
  enabled; unknown names are ignored. A custom provider named like a built-in
  replaces it. The legacy `lyrics_provider_{netease,lrclib}_enabled` toggles
  still disable and are kept in step when the order is saved. If the primary
  is inactive, Musixmatch is used; if that is inactive too there is no primary,
  which matches the previous no-token behaviour.
- **Resolver** (`lyrics_resolver.py`): the primary runs alone and any payload
  wins. Fallbacks run in saved order in waves of 3. Each call is capped by the
  provider's `timeout_seconds` (custom default 5 s; built-ins declare budgets
  above their internal limits). A synced result scoring ≥ 100 stops further
  waves. The winner is chosen by `(score, built-in over custom)` as before.
  Timeouts and crashes record a `ProviderHealth` error (30 s doubling to
  300 s cooldown). Providers in cooldown are skipped, and recently failed ones
  run after healthy ones without changing the saved order.
- **Upgrades** (`lyrics_upgrades/`): they run once on the winner after its
  alternatives are validated. `IsrcTtmlUpgrader` applies to synced payloads
  that carry `LyricsPayload.isrc` and have no word-synced alternative yet. The
  binimum fetch is a public helper, `fetch_ttml_by_isrc`; Musixmatch still
  calls it inline and marks the attempt on its result. The resolver skips a
  second TTML lookup even when storage times out or returns unusable timing.
  A timeout during the Musixmatch song lookup starts the provider cooldown.
  A song miss or a TTML storage timeout leaves Musixmatch available.
  There is no secondary ISRC lookup.
- **Timed formats** (`timed_lyrics_formats.py`): a registry maps `ttml` and
  `lyricsfile` to their parsers. The declared `LyricsAlternative.format` picks
  the parser, and `auto` or an empty format is sniffed (XML `<tt>` vs a YAML
  mapping with `version`/`metadata`). Alternatives travel raw to the browser
  and are converted to canonical JSON only when saved (ADR-002).
- **Hot reload**: the custom loader caches by file `(mtime_ns, size)` and
  re-imports changed files on the next lookup.

## Consequences

- With the default two fallbacks (NetEase, LRCLIB) the behaviour is the same
  single concurrent wave as before. Extra custom providers after the first
  wave only run when the first wave has no good synced result, so their
  position in the list matters.
- Built-in providers now have an outer timeout (Musixmatch 40 s, NetEase
  60 s, LRCLIB 30 s). This only cuts off pathological cases.
- The custom loader runs on every lookup (a cheap `stat` per file), because a
  custom provider can now be the primary or replace a built-in.
- `pyyaml` is a runtime dependency.
