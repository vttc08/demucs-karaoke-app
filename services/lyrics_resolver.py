"""Lyrics provider orchestration: primary first, then bounded fallback waves.

Flow for one lookup:
1. The primary provider (default Musixmatch) runs alone; any payload wins.
2. Remaining active providers run in waves of ``FALLBACK_CONCURRENCY``, each
   call capped by the provider's ``timeout_seconds`` (custom default 5s).
   After a wave, a synced result scoring at least ``GOOD_ENOUGH_SCORE`` stops
   further waves; otherwise the next wave runs. The best payload across all
   waves wins by ``(word-timed good-enough result, score, built-in over custom)``:
   provider scores are not on one scale, so a high-scoring line-only result
   must not discard another good synced result that carries word timing.
3. Providers that time out or crash get a ``ProviderHealth`` cooldown
   (30s doubling to 300s) and are skipped while cooling down; providers whose
   last call failed run after healthy ones without changing the saved order.
4. Upgraders (e.g. ISRC -> TTML) run once on the winner, after its
   alternatives are validated against the timed-format registry.
"""
from __future__ import annotations

import asyncio
import dataclasses
import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

from services.lyrics_provider_config import ProviderPlan, ProviderPlanEntry
from services.lyrics_types import InferredSong, LyricsPayload, LyricsProvider
from services.lyrics_upgrades import LyricsUpgrader, default_upgraders
from services import rate_limit
from services.rate_limit import ProviderError, ProviderHealth
from services.timed_lyrics_formats import is_word_synced_alternative, validate_alternatives

logger = logging.getLogger(__name__)

DEFAULT_PROVIDER_TIMEOUT_SECONDS = 5.0
FALLBACK_CONCURRENCY = 3
GOOD_ENOUGH_SCORE = 100.0

# Health persists across requests and LyricsService instances, keyed by provider name.
_provider_health: dict[str, ProviderHealth] = {}


def provider_health(name: str) -> ProviderHealth:
    health = _provider_health.get(name)
    if health is None:
        health = _provider_health[name] = ProviderHealth(f"lyrics:{name}")
    return health


def reset_lyrics_provider_health() -> None:
    """Clear cooldowns (tests and benchmarks)."""
    _provider_health.clear()


def provider_timeout(provider: LyricsProvider) -> float:
    value = getattr(provider, "timeout_seconds", None)
    try:
        timeout = float(value) if value is not None else DEFAULT_PROVIDER_TIMEOUT_SECONDS
    except (TypeError, ValueError):
        timeout = DEFAULT_PROVIDER_TIMEOUT_SECONDS
    return timeout if timeout > 0 else DEFAULT_PROVIDER_TIMEOUT_SECONDS


def score_payload(payload: LyricsPayload) -> float:
    if payload.provider_score is not None:
        return float(payload.provider_score)
    provider_details = payload.provider_details or {}
    selected_score = provider_details.get("selected_score")
    if isinstance(selected_score, (int, float)):
        return float(selected_score)
    return 0.0


@dataclass
class LyricsResolveTrace:
    tried: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    results: dict[str, float] = field(default_factory=dict)
    waves: int = 0
    winner: Optional[str] = None
    upgrades: list[str] = field(default_factory=list)
    elapsed_ms: int = 0

    def summary(self) -> str:
        return (
            f"winner={self.winner} tried={self.tried} results={self.results} "
            f"errors={self.errors} skipped={self.skipped} waves={self.waves} "
            f"upgrades={self.upgrades} elapsed_ms={self.elapsed_ms}"
        )


_Normalizer = Callable[[LyricsProvider, InferredSong, object], Optional[LyricsPayload]]


class LyricsResolver:
    """Runs a ``ProviderPlan`` for one inferred song."""

    def __init__(
        self,
        normalize: _Normalizer,
        upgraders: Optional[Sequence[LyricsUpgrader]] = None,
        *,
        concurrency: int = FALLBACK_CONCURRENCY,
        good_enough_score: float = GOOD_ENOUGH_SCORE,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._normalize = normalize
        self._upgraders = list(upgraders) if upgraders is not None else default_upgraders()
        self._concurrency = max(1, int(concurrency))
        self._good_enough_score = good_enough_score
        self._clock = clock

    async def resolve(
        self, inferred_song: InferredSong, plan: ProviderPlan
    ) -> tuple[Optional[LyricsPayload], LyricsResolveTrace]:
        started = self._clock()
        trace = LyricsResolveTrace()
        winner = None

        if plan.primary is not None:
            if self._skip_reason(plan.primary, trace) is None:
                outcome = await self._call(plan.primary, inferred_song, trace)
                if outcome is not None:
                    winner = (plan.primary, outcome)

        if winner is None:
            winner = await self._run_fallbacks(inferred_song, plan, trace)

        payload = None
        if winner is not None:
            entry, payload = winner
            trace.winner = entry.name
            payload = await self._apply_upgrades(payload, trace)

        trace.elapsed_ms = int((self._clock() - started) * 1000)
        logger.info("Lyrics provider resolve title=%r %s", inferred_song.title, trace.summary())
        return payload, trace

    async def _run_fallbacks(
        self, inferred_song: InferredSong, plan: ProviderPlan, trace: LyricsResolveTrace
    ) -> Optional[tuple[ProviderPlanEntry, LyricsPayload]]:
        candidates = [entry for entry in plan.fallbacks if self._skip_reason(entry, trace) is None]
        # Stable sort: healthy providers keep the saved order; recently failed ones go last.
        candidates.sort(key=lambda entry: provider_health(entry.name).last_error_kind is not None)

        found: list[tuple[ProviderPlanEntry, LyricsPayload]] = []
        for start in range(0, len(candidates), self._concurrency):
            wave = candidates[start : start + self._concurrency]
            trace.waves += 1
            outcomes = await asyncio.gather(*(self._call(entry, inferred_song, trace) for entry in wave))
            found.extend((entry, payload) for entry, payload in zip(wave, outcomes) if payload is not None)
            best = self._best(found)
            if best is not None and best[1].is_synced and score_payload(best[1]) >= self._good_enough_score:
                break
        return self._best(found)

    def _best(
        self,
        found: list[tuple[ProviderPlanEntry, LyricsPayload]],
    ) -> Optional[tuple[ProviderPlanEntry, LyricsPayload]]:
        if not found:
            return None

        def rank(item: tuple[ProviderPlanEntry, LyricsPayload]) -> tuple[bool, float, int]:
            entry, payload = item
            score = score_payload(payload)
            word_timed = (
                payload.is_synced
                and score >= self._good_enough_score
                and any(is_word_synced_alternative(alt) for alt in payload.alternatives)
            )
            return word_timed, score, 0 if entry.is_custom else 1

        # max() keeps the first of equal keys, so ties resolve in saved order.
        return max(found, key=rank)

    @staticmethod
    def _skip_reason(entry: ProviderPlanEntry, trace: LyricsResolveTrace) -> Optional[str]:
        health = provider_health(entry.name)
        if not health.available():
            reason = f"cooldown:{int(health.cooldown_remaining())}s"
            trace.skipped[entry.name] = reason
            return reason
        return None

    async def _call(
        self, entry: ProviderPlanEntry, inferred_song: InferredSong, trace: LyricsResolveTrace
    ) -> Optional[LyricsPayload]:
        trace.tried.append(entry.name)
        health = provider_health(entry.name)
        timeout = provider_timeout(entry.provider)
        logger.debug("Searching lyrics provider=%s custom=%s timeout=%.1fs", entry.name, entry.is_custom, timeout)
        try:
            result = await asyncio.wait_for(
                entry.provider.fetch(inferred_song, title=inferred_song.title, artist=inferred_song.artist),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            cooldown = health.record_error(ProviderError(rate_limit.TIMEOUT))
            trace.errors[entry.name] = "timeout"
            logger.warning(
                "Lyrics provider timed out provider=%s custom=%s provider_budget=%.1fs cooldown=%.0fs",
                entry.name,
                entry.is_custom,
                timeout,
                cooldown,
            )
            return None
        except Exception:
            cooldown = health.record_error(ProviderError(rate_limit.SERVER))
            trace.errors[entry.name] = "crash"
            logger.exception(
                "Lyrics provider raised provider=%s custom=%s title=%r artist=%r cooldown=%.0fs",
                entry.name,
                entry.is_custom,
                inferred_song.title,
                inferred_song.artist,
                cooldown,
            )
            return None

        health.record_success()
        payload = self._normalize(entry.provider, inferred_song, result)
        if payload is None:
            logger.debug("Lyrics provider found nothing provider=%s custom=%s", entry.name, entry.is_custom)
            return None
        # Validate per candidate so winner selection only counts usable word timing.
        alternatives = validate_alternatives(payload.alternatives)
        if alternatives != payload.alternatives:
            payload = dataclasses.replace(payload, alternatives=alternatives)
        trace.results[entry.name] = score_payload(payload)
        return payload

    async def _apply_upgrades(self, payload: LyricsPayload, trace: LyricsResolveTrace) -> LyricsPayload:
        alternatives = validate_alternatives(payload.alternatives)
        if alternatives != payload.alternatives:
            payload = dataclasses.replace(payload, alternatives=alternatives)

        for upgrader in self._upgraders:
            try:
                if not upgrader.applies(payload):
                    continue
                extra = validate_alternatives(await upgrader.upgrade(payload))
            except Exception:
                logger.exception("Lyrics upgrader failed upgrader=%s provider=%s", upgrader.name, payload.provider)
                continue
            if extra:
                trace.upgrades.append(upgrader.name)
                payload = dataclasses.replace(payload, alternatives=payload.alternatives + extra)
        return payload
