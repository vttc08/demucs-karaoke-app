"""Tests for provider rate limiting, cooldowns and safe JSON requests."""
from .common import *

from services import rate_limit as rl


class _Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_token_bucket_spends_burst_then_refills():
    clock = _Clock()
    bucket = rl.TokenBucket(rate_per_second=2.0, burst=2, clock=clock)
    assert bucket.try_acquire() and bucket.try_acquire()
    assert not bucket.try_acquire()
    assert bucket.seconds_until_token() == pytest.approx(0.5)
    clock.now += 0.5
    assert bucket.try_acquire()


def test_provider_health_rate_limit_honours_retry_after_with_bounded_jitter():
    clock = _Clock()
    health = rl.ProviderHealth("x", clock=clock, rng=lambda: 1.0)
    seconds = health.record_error(rl.ProviderError(rl.RATE_LIMITED, status=429, retry_after=10))
    assert seconds == pytest.approx(13.0)
    assert not health.available()
    clock.now += 13.0
    assert health.available()


def test_provider_health_auth_cools_down_for_an_hour():
    clock = _Clock()
    health = rl.ProviderHealth("x", clock=clock, rng=lambda: 0.0)
    assert health.record_error(rl.ProviderError(rl.AUTH, status=403)) == 3600.0


def test_provider_health_server_errors_back_off_and_reset_on_success():
    clock = _Clock()
    health = rl.ProviderHealth("x", clock=clock, rng=lambda: 0.0)
    assert health.record_error(rl.ProviderError(rl.SERVER)) == 30.0
    assert health.record_error(rl.ProviderError(rl.TIMEOUT)) == 60.0
    health.record_success()
    assert health.record_error(rl.ProviderError(rl.SERVER)) == 30.0


def test_provider_health_bad_response_does_not_cool_down():
    health = rl.ProviderHealth("x", clock=_Clock())
    assert health.record_error(rl.ProviderError(rl.BAD_RESPONSE, status=400)) == 0.0
    assert health.available()


def test_parse_retry_after():
    assert rl.parse_retry_after("12") == 12.0
    assert rl.parse_retry_after("Wed, 21 Oct 2026 07:28:00 GMT") is None
    assert rl.parse_retry_after(None) is None


def _client_for(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    ("status", "headers", "kind", "retry_after"),
    [
        (429, {"Retry-After": "7"}, rl.RATE_LIMITED, 7.0),
        (403, {}, rl.AUTH, None),
        (503, {"Retry-After": "1"}, rl.SERVER, 1.0),
        (404, {}, rl.BAD_RESPONSE, None),
    ],
)
def test_request_json_classifies_http_errors(status, headers, kind, retry_after):
    async def run():
        async with _client_for(lambda request: httpx.Response(status, headers=headers, json={})) as client:
            await rl.request_json(client, "https://api.example/search", params={"api_key": "secret"})

    with pytest.raises(rl.ProviderError) as excinfo:
        asyncio.run(run())
    assert excinfo.value.kind == kind
    assert excinfo.value.retry_after == retry_after
    assert "secret" not in str(excinfo.value)


def test_request_json_maps_timeouts_without_url():
    def handler(request):
        raise httpx.ReadTimeout("timed out", request=request)

    async def run():
        async with _client_for(handler) as client:
            await rl.request_json(client, "https://api.example/search", params={"api_key": "secret"})

    with pytest.raises(rl.ProviderError) as excinfo:
        asyncio.run(run())
    assert excinfo.value.kind == rl.TIMEOUT
    assert excinfo.value.__cause__ is None and "secret" not in str(excinfo.value)


def test_describe_http_error_omits_url():
    request = httpx.Request("GET", "https://api.example/x?usertoken=secret")
    error = httpx.HTTPStatusError("boom https://api.example/x?usertoken=secret", request=request, response=httpx.Response(401, request=request))
    assert rl.describe_http_error(error) == "HTTPStatusError status=401"


def test_build_httpx_client_kwargs_uses_supported_proxy(monkeypatch):
    from services import lyrics_types

    for proxy in ("http://proxy:3128", "socks5://proxy:1080", "socks5h://proxy:1080"):
        monkeypatch.setattr(settings, "ytdlp_proxy_url", proxy)
        assert lyrics_types.build_httpx_client_kwargs(timeout=1.0)["proxy"] == proxy


def test_build_httpx_client_kwargs_skips_unsupported_socks4_proxy(monkeypatch, caplog):
    from services import lyrics_types

    monkeypatch.setattr(settings, "ytdlp_proxy_url", "socks4://proxy:1080")
    monkeypatch.setattr(lyrics_types, "_warned_proxy_schemes", set())
    with caplog.at_level(logging.WARNING, logger="services.lyrics_types"):
        kwargs = lyrics_types.build_httpx_client_kwargs(timeout=1.0)
        lyrics_types.build_httpx_client_kwargs(timeout=1.0)
    assert "proxy" not in kwargs
    assert sum("socks4" in record.getMessage() for record in caplog.records) == 1


def test_socks_proxy_client_can_be_constructed(monkeypatch):
    # httpx needs socksio (httpx[socks]) for SOCKS proxies; constructing must not raise.
    from services import lyrics_types

    monkeypatch.setattr(settings, "ytdlp_proxy_url", "socks5h://127.0.0.1:1080")
    httpx.AsyncClient(**lyrics_types.build_httpx_client_kwargs(timeout=1.0))
