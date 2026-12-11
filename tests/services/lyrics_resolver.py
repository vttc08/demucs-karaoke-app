"""Lyrics provider plan, resolver waves/timeouts/health, and custom hot reload."""
import asyncio
import json
import os
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from config import settings
from models import DemucsHealthResponse, RuntimeSetting, RuntimeSettingsUpdateRequest
from services import lyrics_resolver
from services.lyrics_provider_config import (
    ProviderPlan,
    ProviderPlanEntry,
    build_provider_plan,
    normalize_provider_order,
    parse_provider_order,
)
from services.lyrics_providers import MusixmatchLyricsProvider
from services.lyrics_resolver import LyricsResolver, provider_health
from services.lyrics_service import LyricsService
from services.lyrics_types import InferredSong, LyricsAlternative, LyricsPayload
from services.runtime_settings_service import RuntimeSettingsService
from .common import db_session  # noqa: F401 - fixture


class _Provider:
    def __init__(
        self, name, *, score=50.0, synced=True, delay=0.0, raises=None, timeout=None, configured=True, alternatives=(),
    ):
        self.name = name
        self.alternatives = alternatives
        self.score = score
        self.synced = synced
        self.delay = delay
        self.raises = raises
        self.calls = 0
        self._configured = configured
        if timeout is not None:
            self.timeout_seconds = timeout

    def is_configured(self):
        return self._configured

    async def fetch(self, inferred_song, **_kwargs):
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.raises:
            raise self.raises
        if self.score is None:
            return None
        return LyricsPayload(
            lyrics=f"[00:01.00]{self.name}" if self.synced else self.name,
            is_synced=self.synced,
            provider=self.name,
            inferred_song=inferred_song,
            provider_score=self.score,
            alternatives=self.alternatives,
        )


def _song():
    return InferredSong(title="Song", artist="Artist", source="input")


def _plan(*providers, primary=None, custom=()):
    entries = [
        ProviderPlanEntry(provider=p, name=p.name, is_custom=p.name in custom, enabled=True, configured=True)
        for p in providers
    ]
    primary_entry = next((entry for entry in entries if entry.name == primary), None)
    return ProviderPlan(entries=entries, primary=primary_entry)


def _resolve(plan, **kwargs):
    resolver = LyricsResolver(normalize=LyricsService()._normalize_provider_result, upgraders=[], **kwargs)
    return asyncio.run(resolver.resolve(_song(), plan))


@pytest.mark.parametrize("timed_out", [True, False], ids=["http-timeout", "song-miss"])
def test_musixmatch_falls_back_and_only_cools_down_on_timeout(monkeypatch, timed_out):
    primary = MusixmatchLyricsProvider(token="test")
    macro = AsyncMock(return_value={}, side_effect=httpx.ReadTimeout("timeout") if timed_out else None)
    monkeypatch.setattr(primary, "_request_macro", macro)
    fallback = _Provider("fallback")
    plan = _plan(primary, fallback, primary=primary.name)

    first, trace = _resolve(plan)
    second, next_trace = _resolve(plan)

    assert first.provider == second.provider == "fallback"
    assert trace.errors == ({"musixmatch": "timeout"} if timed_out else {})
    assert ("musixmatch" in next_trace.skipped) == timed_out
    assert macro.await_count == (1 if timed_out else 2)


def test_resolver_primary_short_circuits_fallbacks():
    primary = _Provider("musixmatch", score=10.0, synced=False)
    fallback = _Provider("netease", score=200.0)

    payload, trace = _resolve(_plan(primary, fallback, primary="musixmatch"))

    assert payload.provider == "musixmatch"
    assert fallback.calls == 0
    assert trace.winner == "musixmatch"


def test_resolver_runs_fallbacks_in_waves_and_stops_when_good_enough():
    providers = [_Provider(f"p{i}", score=50.0) for i in range(5)]
    providers[1].score = 130.0
    providers.append(_Provider("late", score=250.0))

    payload, trace = _resolve(_plan(*providers), concurrency=3)

    assert payload.provider == "p1"
    assert trace.waves == 1
    assert [p.calls for p in providers] == [1, 1, 1, 0, 0, 0]


def test_resolver_continues_waves_until_synced_good_result():
    providers = [_Provider("a", score=60.0), _Provider("b", score=150.0, synced=False), _Provider("c", score=180.0)]

    payload, trace = _resolve(_plan(*providers), concurrency=1)

    assert trace.waves == 3
    assert payload.provider == "c"


WORD_TTML = (
    '<tt><body><p begin="1s" end="3s"><span begin="1s" end="2s">a</span>'
    '<span begin="2s" end="3s">b</span></p></body></tt>'
)


def test_resolver_prefers_good_word_timed_result_over_higher_line_score():
    word = LyricsAlternative(WORD_TTML, "ttml", "words", True)
    broken = LyricsAlternative("<tt><body><p begin='1s'>a b</p></body></tt>", "ttml", "broken", True)
    providers = [
        _Provider("lines", score=240.0),
        _Provider("words", score=120.0, alternatives=(word,)),
        _Provider("weak", score=60.0, alternatives=(word,)),
        _Provider("broken", score=130.0, alternatives=(broken,)),
    ]

    payload, _trace = _resolve(_plan(*providers), concurrency=4)

    assert payload.provider == "words"


def test_resolver_prefers_builtin_on_score_tie():
    builtin = _Provider("lrclib", score=100.0, synced=False)
    custom = _Provider("mine", score=100.0, synced=False)

    payload, _trace = _resolve(_plan(custom, builtin, custom=("mine",)))

    assert payload.provider == "lrclib"


def test_resolver_times_out_slow_custom_provider_with_default_and_cools_it_down(monkeypatch):
    monkeypatch.setattr(lyrics_resolver, "DEFAULT_PROVIDER_TIMEOUT_SECONDS", 0.05)
    slow = _Provider("slow", delay=1.0)
    fast = _Provider("fast", score=40.0)

    payload, trace = _resolve(_plan(slow, fast, custom=("slow",)))

    assert payload.provider == "fast"
    assert trace.errors == {"slow": "timeout"}
    assert provider_health("slow").available() is False

    _payload, second = _resolve(_plan(slow, fast, custom=("slow",)))
    assert "slow" in second.skipped
    assert slow.calls == 1


def test_resolver_crash_is_isolated_and_failed_provider_runs_last():
    broken = _Provider("broken", raises=RuntimeError("boom"))
    good = _Provider("good", score=40.0)

    payload, trace = _resolve(_plan(broken, good))
    assert payload.provider == "good"
    assert trace.errors == {"broken": "crash"}

    # Cooldown expired, but its last call failed: healthy providers go first.
    provider_health("broken").reset()
    provider_health("broken").last_error_kind = "server"
    _payload, second = _resolve(_plan(broken, good), concurrency=1)
    assert second.tried == ["good", "broken"]


def test_resolver_honours_provider_timeout_attribute():
    assert lyrics_resolver.provider_timeout(_Provider("x", timeout=12)) == 12.0
    assert lyrics_resolver.provider_timeout(_Provider("x")) == lyrics_resolver.DEFAULT_PROVIDER_TIMEOUT_SECONDS
    assert lyrics_resolver.provider_timeout(_Provider("x", timeout="bad")) == 5.0


def test_resolver_applies_upgrades_to_winner_only():
    class Upgrader:
        name = "fake-upgrade"

        def __init__(self):
            self.seen = []

        def applies(self, payload):
            return True

        async def upgrade(self, payload):
            self.seen.append(payload.provider)
            raise RuntimeError("upgrade failures never drop lyrics")

    upgrader = Upgrader()
    resolver = LyricsResolver(normalize=LyricsService()._normalize_provider_result, upgraders=[upgrader])
    payload, _trace = asyncio.run(resolver.resolve(_song(), _plan(_Provider("a"), _Provider("b", score=90.0))))

    assert payload.provider == "b"
    assert upgrader.seen == ["b"]


def test_provider_plan_applies_order_toggles_primary_and_custom_override(monkeypatch):
    monkeypatch.setattr(
        settings,
        "lyrics_provider_order",
        json.dumps([{"name": "lrclib", "enabled": True}, {"name": "ghost"}, {"name": "netease", "enabled": False}]),
    )
    monkeypatch.setattr(settings, "lyrics_provider_primary", "mine")
    builtins = [_Provider("musixmatch", configured=False), _Provider("netease"), _Provider("lrclib")]
    custom_musixmatch = _Provider("musixmatch")
    customs = [_Provider("mine"), custom_musixmatch]

    plan = build_provider_plan(builtins, customs)

    assert [entry.name for entry in plan.entries] == ["lrclib", "netease", "musixmatch", "mine"]
    assert plan.primary.name == "mine"
    assert [entry.name for entry in plan.fallbacks] == ["lrclib", "musixmatch"]
    replaced = next(entry for entry in plan.entries if entry.name == "musixmatch")
    assert replaced.provider is custom_musixmatch and replaced.is_custom


def test_provider_plan_primary_falls_back_to_musixmatch_then_none(monkeypatch):
    monkeypatch.setattr(settings, "lyrics_provider_primary", "netease")
    monkeypatch.setattr(settings, "lyrics_provider_netease_enabled", False)

    plan = build_provider_plan([_Provider("musixmatch"), _Provider("netease"), _Provider("lrclib")], [])
    assert plan.primary.name == "musixmatch"

    # No Musixmatch token: no primary, every active provider is a fallback (old behaviour).
    plan = build_provider_plan([_Provider("musixmatch", configured=False), _Provider("lrclib")], [])
    assert plan.primary is None
    assert [entry.name for entry in plan.fallbacks] == ["lrclib"]


def test_provider_order_parsing_is_tolerant_and_validation_is_strict():
    assert parse_provider_order("not json") == []
    assert [e.name for e in parse_provider_order('["a", {"name": "b", "enabled": false}, "a"]')] == ["a", "b"]
    with pytest.raises(ValueError):
        normalize_provider_order([{"name": ""}])
    with pytest.raises(ValueError):
        normalize_provider_order({"name": "a"})


def test_custom_provider_hot_reloads_when_file_changes(tmp_path, monkeypatch):
    provider_file = tmp_path / "reloadable.py"
    template = """
class LyricsProvider:
    name = "reloadable"

    async def fetch(self, inferred_song, **kwargs):
        return "{text}"
"""
    provider_file.write_text(template.format(text="version one"), encoding="utf-8")
    monkeypatch.setattr(settings, "musixmatch_token", "")
    monkeypatch.setattr(settings, "lyrics_provider_netease_enabled", False)
    monkeypatch.setattr(settings, "lyrics_provider_lrclib_enabled", False)
    monkeypatch.setattr(settings, "lyrics_provider_custom_paths", str(tmp_path))
    service = LyricsService()

    first = asyncio.run(service.resolve_lyrics(title="Song", artist="Artist", infer=False))
    provider_file.write_text(template.format(text="version two!"), encoding="utf-8")
    stat = provider_file.stat()
    os.utime(provider_file, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    second = asyncio.run(service.resolve_lyrics(title="Song", artist="Artist", infer=False))

    assert first.lyrics == "version one"
    assert second.lyrics == "version two!"


def test_runtime_settings_persist_lyrics_provider_order_and_primary(db_session, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "lyrics_provider_netease_enabled", True)
    monkeypatch.setattr(settings, "lyrics_provider_lrclib_enabled", True)
    service = RuntimeSettingsService()
    with patch.object(
        RuntimeSettingsService,
        "get_demucs_health",
        return_value=DemucsHealthResponse(api_url="http://127.0.0.1:8001", healthy=True, detail="ok"),
    ):
        result = service.update_settings(
            RuntimeSettingsUpdateRequest(
                lyrics_provider_primary="lrclib",
                lyrics_provider_order=[
                    {"name": "lrclib", "enabled": True},
                    {"name": "netease", "enabled": False},
                    {"name": "mine", "enabled": True},
                ],
            ),
            db_session,
        )

    assert result.lyrics_provider_primary == "lrclib"
    assert [item.name for item in result.lyrics_provider_order] == ["lrclib", "netease", "mine"]
    # Legacy toggle follows the ordered list.
    assert result.lyrics_provider_netease_enabled is False
    stored = {row.key: row.value for row in db_session.query(RuntimeSetting).all()}
    assert stored["lyrics_provider_primary"] == "lrclib"
    assert json.loads(stored["lyrics_provider_order"])[1] == {"name": "netease", "enabled": False}
    assert stored["lyrics_provider_netease_enabled"] == "false"

    monkeypatch.setattr(settings, "lyrics_provider_order", "")
    monkeypatch.setattr(settings, "lyrics_provider_primary", "musixmatch")
    service.load_persisted_settings(db_session)
    assert settings.lyrics_provider_primary == "lrclib"
    assert [entry.name for entry in parse_provider_order(settings.lyrics_provider_order)] == ["lrclib", "netease", "mine"]
