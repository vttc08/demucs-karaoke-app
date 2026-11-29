"""Tests for the concurrent metadata resolver (race / wait_all / sequential)."""
from .common import *

import json as _json

from services.metadata_providers.base import MetadataCandidate, MetadataProvider
from services.metadata_resolver import RACE, SEQUENTIAL, WAIT_ALL, MetadataResolver
from services.rate_limit import AUTH, ProviderError
from services.title_parser import HIGH, parse_title

RAW = "Enchanted - Taylor Swift (Karaoke)"


class _Provider(MetadataProvider):
    def __init__(self, name, *, delay=0.0, candidates=(), error=None, priority=10, enabled=True):
        self.name = name
        self.priority = priority
        super().__init__(rate_per_second=100.0, burst=100)
        self.delay = delay
        self.candidates = list(candidates)
        self.error = error
        self._enabled = enabled
        self.calls = 0
        self.cancelled = False

    def enabled(self):
        return self._enabled

    async def search(self, query):
        self.calls += 1
        try:
            await asyncio.sleep(self.delay)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        if self.error:
            raise self.error
        return [MetadataCandidate(t, a, d, rank, self.name) for rank, (t, a, d) in enumerate(self.candidates)]


STRONG_HIT = [("Enchanted", "Taylor Swift", 352)]


def _resolve(providers, raw=RAW, strategy=RACE, budget=1.0, **kwargs):
    resolver = MetadataResolver(lambda: providers, budget_seconds=budget, strategy=strategy)
    return asyncio.run(resolver.resolve(parse_title(raw), raw_title=raw, **kwargs))


def test_race_returns_first_strong_match_and_cancels_the_rest():
    fast = _Provider("deezer", delay=0.0, candidates=STRONG_HIT)
    slow = _Provider("lrclib", delay=0.5, candidates=STRONG_HIT, priority=30)
    match, trace = _resolve([fast, slow])
    assert match.candidate.provider == "deezer"
    assert slow.cancelled
    assert trace.winner == "deezer" and trace.elapsed_ms < 400
    assert trace.skipped == {"lrclib": "cancelled"} and trace.errors == {}


def test_race_waits_for_strong_when_first_result_is_weak():
    weak = _Provider("deezer", candidates=[("Kissing Everywhere", "Unknown Singer", 245)])
    strong = _Provider(
        "lrclib", delay=0.05, candidates=[("Kissing Everywhere", "Miriam Yeung", 300)], priority=30
    )
    # Only the second provider's artist appears in the channel, making it strong.
    match, _trace = _resolve([weak, strong], raw="Kissing Everywhere", channel="Miriam Yeung", duration=245)
    assert match.candidate.provider == "lrclib" and match.level == "strong"


def test_weak_matches_wait_for_all_and_pick_best():
    a = _Provider("deezer", candidates=[("Kissing Everywhere", "Singer Ace", 250)])
    b = _Provider("lrclib", delay=0.02, candidates=[("Kissing Everywhere", "Singer Bee", 246)], priority=30)
    match, trace = _resolve([a, b], raw="Kissing Everywhere", duration=246)
    assert match.candidate.artist == "Singer Bee"
    assert set(trace.tried) == {"deezer", "lrclib"}


def test_budget_timeout_returns_none_and_cancels():
    slow = _Provider("deezer", delay=1.0, candidates=STRONG_HIT)
    match, trace = _resolve([slow], budget=0.05)
    assert match is None and slow.cancelled
    assert trace.errors == {"deezer": "budget"}


def test_unavailable_providers_are_skipped_without_calls():
    cooling = _Provider("deezer", candidates=STRONG_HIT)
    cooling.health.record_error(ProviderError(AUTH))
    empty = _Provider("lastfm", candidates=STRONG_HIT, priority=20)
    while empty.bucket.try_acquire():
        pass
    disabled = _Provider("ytmusic", candidates=STRONG_HIT, enabled=False, priority=40)
    match, trace = _resolve([cooling, empty, disabled])
    assert match is None
    assert (cooling.calls, empty.calls, disabled.calls) == (0, 0, 0)
    assert trace.skipped == {"deezer": "cooldown", "lastfm": "rate_limit"}


def test_provider_error_starts_cooldown_and_others_still_answer():
    broken = _Provider("deezer", error=ProviderError(AUTH, status=403))
    ok = _Provider("lrclib", delay=0.01, candidates=STRONG_HIT, priority=30)
    match, trace = _resolve([broken, ok])
    assert match.candidate.provider == "lrclib"
    assert trace.errors["deezer"] == "auth"
    assert not broken.health.available()


def test_unexpected_provider_exception_is_contained():
    crashing = _Provider("deezer", error=RuntimeError("boom"))
    match, trace = _resolve([crashing])
    assert match is None and trace.errors == {"deezer": "crash"}


def test_sequential_stops_at_first_strong_match():
    first = _Provider("deezer", candidates=STRONG_HIT)
    second = _Provider("lrclib", candidates=STRONG_HIT, priority=30)
    match, trace = _resolve([second, first], strategy=SEQUENTIAL)
    assert match.candidate.provider == "deezer"
    assert second.calls == 0 and trace.tried == ["deezer"]


def test_wait_all_queries_every_provider():
    a = _Provider("deezer", candidates=STRONG_HIT)
    b = _Provider("lrclib", delay=0.02, candidates=STRONG_HIT, priority=30)
    match, trace = _resolve([a, b], strategy=WAIT_ALL)
    assert match.candidate.provider == "deezer"
    assert b.calls == 1 and not b.cancelled


def test_query_uses_parsed_artist_and_title():
    provider = _Provider("deezer", candidates=STRONG_HIT)
    _match, trace = _resolve([provider])
    assert trace.query == "Enchanted Taylor Swift"


class _RecordedProvider(MetadataProvider):
    def __init__(self, name, responses, priority):
        self.name = name
        self.priority = priority
        super().__init__(rate_per_second=1000.0, burst=1000)
        self.responses = responses

    async def search(self, query):
        rows = self.responses.get(query, [])
        return [MetadataCandidate(t, a, d, rank, self.name) for rank, (t, a, d) in enumerate(rows)]


def _corpus_outcomes(provider_names, context):
    from tests.services.title_parser import _judge
    from types import SimpleNamespace
    from services.metadata_gate import clean_candidate_title

    root = Path(__file__).resolve().parents[1] / "fixtures"
    corpus = _json.loads((root / "metadata_title_corpus.json").read_text(encoding="utf-8"))
    recorded = _json.loads((root / "metadata_provider_responses.json").read_text(encoding="utf-8"))["providers"]
    providers = [_RecordedProvider(name, recorded[name], index) for index, name in enumerate(provider_names)]
    resolver = MetadataResolver(lambda: providers, budget_seconds=5.0)
    outcomes = []
    for item in corpus["items"]:
        kwargs = {"channel": item["channel"], "known_artists": corpus["library_artists"]} if context == "full" else {}
        parsed = parse_title(item["title"], **kwargs)
        result = parsed
        if parsed.confidence != HIGH:
            match, _trace = asyncio.run(
                resolver.resolve(
                    parsed,
                    raw_title=item["title"],
                    channel=kwargs.get("channel"),
                    duration=item.get("duration"),
                    known_artists=kwargs.get("known_artists", ()),
                )
            )
            if match:
                result = SimpleNamespace(title=clean_candidate_title(match.candidate.title), artist=match.candidate.artist)
        outcomes.append(_judge(item, result))
    return {key: outcomes.count(key) for key in ("correct", "wrong", "title_only")}


@pytest.mark.parametrize("context", ["title", "full"])
def test_corpus_race_with_default_providers(context):
    # Recorded Deezer + LRCLIB responses; measured 123 correct / 3 wrong in both contexts.
    counts = _corpus_outcomes(["deezer", "lrclib"], context)
    assert counts["correct"] >= 121, counts
    assert counts["wrong"] <= 4, counts


def test_corpus_race_with_optional_ytmusic():
    # Measured 127 correct / 2 wrong.
    counts = _corpus_outcomes(["deezer", "lrclib", "ytmusic"], "title")
    assert counts["correct"] >= 125, counts
    assert counts["wrong"] <= 3, counts


def test_gate_failure_is_contained(monkeypatch):
    import services.metadata_resolver as resolver_module

    def broken_gate(*_args, **_kwargs):
        raise RuntimeError("gate bug")

    monkeypatch.setattr(resolver_module, "best_match", broken_gate)
    match, trace = _resolve([_Provider("deezer", candidates=STRONG_HIT)])
    assert match is None and trace.errors == {"deezer": "gate"}


def test_slow_cancellation_cleanup_does_not_extend_budget():
    class SlowCleanup(_Provider):
        async def search(self, query):
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                await asyncio.sleep(0.5)  # e.g. a slow connection close
                raise
            return []

    # elapsed_ms is measured inside the resolver (asyncio.run's own shutdown waits are excluded).
    match, trace = _resolve([_Provider("deezer", candidates=STRONG_HIT), SlowCleanup("lrclib", priority=30)])
    assert match.candidate.provider == "deezer"
    assert trace.elapsed_ms < 300
