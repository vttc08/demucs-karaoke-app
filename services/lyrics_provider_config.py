"""User-facing lyrics provider configuration: order, enabled state, primary.

Settings:
- ``lyrics_provider_order``: JSON list ``[{"name": "netease", "enabled": true}, ...]``.
  Providers missing from the list are appended with their default enabled state in discovery order;
  unknown names are ignored, so installing or removing a custom provider never
  needs a settings migration.
- ``lyrics_provider_primary``: provider tried alone before the fallback waves.
- ``lyrics_provider_{netease,lrclib}_enabled``: legacy toggles, still honored
  as hard disables so existing env files and stored settings keep working.

A custom provider whose ``name`` matches a built-in replaces that built-in, so
a broken built-in (e.g. Musixmatch) can be swapped without touching the app.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Optional

from config import settings
from services.lyrics_types import LyricsProvider

logger = logging.getLogger(__name__)

BUILTIN_PROVIDER_NAMES: tuple[str, ...] = (
    "musixmatch", "netease", "lrclib", "betterlyrics", "binilyrics", "kugou", "lyricsplus",
)
# Built-ins that start disabled; ``LYRICS_PROVIDER_<NAME>_ENABLED`` sets the initial state.
OPT_IN_PROVIDER_NAMES = frozenset({"betterlyrics", "binilyrics", "kugou", "lyricsplus"})
DEFAULT_PRIMARY_PROVIDER = "musixmatch"
LEGACY_PROVIDER_TOGGLES = {
    "netease": "lyrics_provider_netease_enabled",
    "lrclib": "lyrics_provider_lrclib_enabled",
}


@dataclass(frozen=True)
class ProviderOrderEntry:
    name: str
    enabled: bool = True


@dataclass(frozen=True)
class ProviderPlanEntry:
    provider: LyricsProvider
    name: str
    is_custom: bool
    enabled: bool
    configured: bool

    @property
    def active(self) -> bool:
        return self.enabled and self.configured


@dataclass(frozen=True)
class ProviderPlan:
    entries: list[ProviderPlanEntry] = field(default_factory=list)
    primary: Optional[ProviderPlanEntry] = None

    @property
    def fallbacks(self) -> list[ProviderPlanEntry]:
        return [entry for entry in self.entries if entry.active and entry is not self.primary]


def parse_provider_order(raw: str | None) -> list[ProviderOrderEntry]:
    """Parse the stored order; malformed values are logged and ignored."""
    value = (raw or "").strip()
    if not value:
        return []
    try:
        return normalize_provider_order(json.loads(value))
    except (ValueError, TypeError) as exc:
        logger.warning("Ignoring invalid lyrics_provider_order setting error=%s", exc)
        return []


def normalize_provider_order(value: Any) -> list[ProviderOrderEntry]:
    """Validate an order payload (list of names or {name, enabled} objects)."""
    if not isinstance(value, list):
        raise ValueError("lyrics_provider_order must be a list")
    entries: list[ProviderOrderEntry] = []
    seen: set[str] = set()
    for item in value:
        if isinstance(item, str):
            name, enabled = item, True
        elif isinstance(item, dict):
            name, enabled = item.get("name"), item.get("enabled", True)
        else:
            raise ValueError("lyrics_provider_order items must be names or {name, enabled} objects")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("lyrics_provider_order names must be non-empty strings")
        if not isinstance(enabled, bool):
            raise ValueError("lyrics_provider_order enabled must be a boolean")
        name = name.strip()
        if name in seen:
            continue
        seen.add(name)
        entries.append(ProviderOrderEntry(name=name, enabled=enabled))
    return entries


def serialize_provider_order(entries: list[ProviderOrderEntry]) -> str:
    return json.dumps([{"name": entry.name, "enabled": entry.enabled} for entry in entries])


def legacy_toggle_enabled(name: str) -> bool:
    toggle = LEGACY_PROVIDER_TOGGLES.get(name)
    return True if toggle is None else bool(getattr(settings, toggle))


def build_provider_plan(
    builtin_providers: list[LyricsProvider],
    custom_providers: list[LyricsProvider],
) -> ProviderPlan:
    """Merge built-in and custom providers with the stored order and primary."""
    discovered: dict[str, tuple[LyricsProvider, bool]] = {}
    for provider in builtin_providers:
        discovered[provider.name] = (provider, False)
    for provider in custom_providers:
        if provider.name in discovered:
            if discovered[provider.name][1]:
                logger.warning("Duplicate custom lyrics provider name ignored name=%s", provider.name)
                continue
            logger.info("Custom lyrics provider replaces built-in name=%s", provider.name)
        discovered[provider.name] = (provider, True)

    stored = parse_provider_order(settings.lyrics_provider_order)
    stored_enabled = {entry.name: entry.enabled for entry in stored}
    ordered_names = [entry.name for entry in stored if entry.name in discovered]
    ordered_names.extend(name for name in discovered if name not in stored_enabled)

    entries = []
    for name in ordered_names:
        provider, is_custom = discovered[name]
        default_enabled = (
            is_custom
            or name not in OPT_IN_PROVIDER_NAMES
            or bool(getattr(settings, f"lyrics_provider_{name}_enabled", False))
        )
        entries.append(
            ProviderPlanEntry(
                provider=provider,
                name=name,
                is_custom=is_custom,
                enabled=stored_enabled.get(name, default_enabled) and (is_custom or legacy_toggle_enabled(name)),
                configured=_is_configured(provider),
            )
        )

    by_name = {entry.name: entry for entry in entries if entry.active}
    configured_primary = (settings.lyrics_provider_primary or "").strip()
    primary = by_name.get(configured_primary) or by_name.get(DEFAULT_PRIMARY_PROVIDER)
    return ProviderPlan(entries=entries, primary=primary)


def _is_configured(provider: LyricsProvider) -> bool:
    check = getattr(provider, "is_configured", None)
    if not callable(check):
        return True
    try:
        return bool(check())
    except Exception:  # pragma: no cover - defensive for custom providers
        logger.exception("Lyrics provider is_configured() failed name=%s", getattr(provider, "name", "?"))
        return False
