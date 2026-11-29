"""Online metadata resolution for title parses that are not confident.

Default strategy is a **race**: every available provider is queried at once,
the first *strong* gated match wins and the rest are cancelled; *weak* matches
wait for the remaining providers (bounded by the budget) and the best is used.
Providers that are disabled, cooling down or out of rate-limit tokens are
skipped without waiting, so a slow or failing API never delays the result
past the budget.

``wait_all`` and ``sequential`` exist for benchmarking (scripts/lyrics_e2e_benchmark.py).
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional, Sequence

from config import settings
from services.metadata_gate import STRONG, GateResult, best_match
from services.metadata_providers.base import MetadataProvider
from services.rate_limit import ProviderError, ProviderUnavailable
from services.title_parser import ParsedTitle

logger = logging.getLogger(__name__)

RACE = "race"
WAIT_ALL = "wait_all"
SEQUENTIAL = "sequential"
STRATEGIES = (RACE, WAIT_ALL, SEQUENTIAL)
_CANCEL_GRACE_SECONDS = 0.05


@dataclass
class ResolveTrace:
    query: str = ""
    strategy: str = RACE
    tried: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    results: dict[str, str] = field(default_factory=dict)
    winner: Optional[str] = None
    level: Optional[str] = None
    elapsed_ms: int = 0

    def summary(self) -> str:
        parts = [f"strategy={self.strategy}", f"tried={','.join(self.tried) or '-'}"]
        if self.skipped:
            parts.append("skipped=" + ",".join(f"{k}:{v}" for k, v in self.skipped.items()))
        if self.errors:
            parts.append("errors=" + ",".join(f"{k}:{v}" for k, v in self.errors.items()))
        if self.results:
            parts.append("results=" + ",".join(f"{k}:{v}" for k, v in self.results.items()))
        parts.append(f"winner={self.winner or '-'}")
        if self.level:
            parts.append(f"level={self.level}")
        parts.append(f"elapsed_ms={self.elapsed_ms}")
        return " ".join(parts)


def build_query(parsed: ParsedTitle, raw_title: str) -> str:
    title = (parsed.title or raw_title).strip()
    return f"{parsed.artist} {title}".strip() if parsed.artist else title


def _default_providers() -> list[MetadataProvider]:
    from services.metadata_providers import default_metadata_providers

    return default_metadata_providers()


class MetadataResolver:
    def __init__(
        self,
        providers: Optional[Callable[[], Sequence[MetadataProvider]]] = None,
        *,
        budget_seconds: Optional[float] = None,
        strategy: str = RACE,
        clock: Callable[[], float] = time.monotonic,
    ):
        if strategy not in STRATEGIES:
            raise ValueError(f"Unknown metadata strategy: {strategy}")
        self._providers = providers or _default_providers
        self._budget_seconds = budget_seconds
        self.strategy = strategy
        self._clock = clock

    def budget(self) -> float:
        if self._budget_seconds is not None:
            return self._budget_seconds
        return max(0.1, float(settings.metadata_inference_budget_seconds))

    async def resolve(
        self,
        parsed: ParsedTitle,
        *,
        raw_title: str,
        channel: Optional[str] = None,
        duration: Optional[int] = None,
        known_artists: Iterable[str] = (),
    ) -> tuple[Optional[GateResult], ResolveTrace]:
        started = self._clock()
        query = build_query(parsed, raw_title)
        trace = ResolveTrace(query=query, strategy=self.strategy)
        known = tuple(known_artists)
        if not query:
            return None, trace

        available: list[MetadataProvider] = []
        for provider in sorted(self._providers(), key=lambda item: item.priority):
            reason = provider.unavailable_reason(query)
            if reason:
                if reason != "disabled":
                    trace.skipped[provider.name] = reason
                continue
            available.append(provider)

        def gate(candidates) -> Optional[GateResult]:
            return best_match(
                candidates,
                raw_title=raw_title,
                parsed=parsed,
                channel=channel,
                duration=duration,
                known_artists=known,
            )

        if self.strategy == SEQUENTIAL:
            winner = await self._sequential(available, query, gate, trace, started)
        else:
            winner = await self._concurrent(available, query, gate, trace, started)

        if winner is not None:
            trace.winner = winner.candidate.provider
            trace.level = winner.level
        trace.elapsed_ms = int((self._clock() - started) * 1000)
        logger.debug("Metadata resolver query_length=%s %s", len(query), trace.summary())
        return winner, trace

    async def _call(self, provider: MetadataProvider, query: str, gate, trace: ResolveTrace) -> Optional[GateResult]:
        trace.tried.append(provider.name)
        try:
            candidates = await provider.lookup(query)
        except ProviderUnavailable as error:
            trace.skipped[provider.name] = error.reason
            return None
        except ProviderError as error:
            trace.errors[provider.name] = error.kind
            return None
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Metadata provider crashed provider=%s", provider.name)
            trace.errors[provider.name] = "crash"
            return None
        try:
            result = gate(candidates)
        except Exception:
            logger.exception("Metadata gate failed provider=%s", provider.name)
            trace.errors[provider.name] = "gate"
            return None
        trace.results[provider.name] = result.level if result else f"none/{len(candidates)}"
        return result

    async def _concurrent(self, providers, query, gate, trace, started) -> Optional[GateResult]:
        if not providers:
            return None
        tasks = {
            asyncio.create_task(self._call(provider, query, gate, trace)): provider for provider in providers
        }
        pending = set(tasks)
        accepted: list[tuple[GateResult, MetadataProvider]] = []
        cancel_reason = "budget"
        try:
            while pending:
                remaining = self.budget() - (self._clock() - started)
                if remaining <= 0:
                    break
                done, pending = await asyncio.wait(pending, timeout=remaining, return_when=asyncio.FIRST_COMPLETED)
                if not done:
                    break
                for task in done:
                    result = task.result()
                    if result is not None:
                        accepted.append((result, tasks[task]))
                if self.strategy == RACE and any(result.level == STRONG for result, _ in accepted):
                    cancel_reason = "cancelled"
                    break
        finally:
            for task in pending:
                task.cancel()
                if cancel_reason == "cancelled":
                    trace.skipped.setdefault(tasks[task].name, "cancelled")
                else:
                    trace.errors.setdefault(tasks[task].name, "budget")
            if pending:
                # Give cancelled requests a moment to close; never extend the budget further.
                await asyncio.wait(pending, timeout=_CANCEL_GRACE_SECONDS)
        return self._pick(accepted)

    async def _sequential(self, providers, query, gate, trace, started) -> Optional[GateResult]:
        weak: list[tuple[GateResult, MetadataProvider]] = []
        for provider in providers:
            remaining = self.budget() - (self._clock() - started)
            if remaining <= 0:
                trace.errors.setdefault(provider.name, "budget")
                continue
            try:
                result = await asyncio.wait_for(self._call(provider, query, gate, trace), timeout=remaining)
            except asyncio.TimeoutError:
                trace.errors[provider.name] = "budget"
                continue
            if result is None:
                continue
            if result.level == STRONG:
                return result
            weak.append((result, provider))
        return self._pick(weak)

    @staticmethod
    def _pick(accepted: list[tuple[GateResult, MetadataProvider]]) -> Optional[GateResult]:
        if not accepted:
            return None
        return max(
            accepted,
            key=lambda item: (item[0].level == STRONG, item[0].score, -item[1].priority),
        )[0]
