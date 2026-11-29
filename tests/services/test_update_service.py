import httpx
import pytest

from services import update_service


@pytest.mark.parametrize(
    "tag, available, ttl",
    [
        ("v1.10", True, 86400),
        ("v1.9.0", False, 86400),
        ("v1.8", False, 86400),
        ("invalid", False, 300),
        (None, False, 300),
    ],
)
def test_lazy_release_check(monkeypatch, tag, available, ttl):
    clock = 50
    calls = []
    monkeypatch.setenv("KARAOKE_VERSION", "1.9")
    monkeypatch.setattr(update_service, "monotonic", lambda: clock)

    def get(url, timeout):
        calls.append(url)
        return httpx.Response(
            200 if tag else 404,
            json={"tag_name": tag},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(update_service.httpx, "get", get)
    service = update_service.UpdateService()
    assert service.check().update_available is available
    clock += ttl - 1
    service.check()
    assert len(calls) == 1
    clock += 1
    service.check()
    assert len(calls) == 2


def test_network_failure_recovers_on_next_expired_check(monkeypatch):
    clock = 0
    monkeypatch.setattr(update_service, "monotonic", lambda: clock)
    monkeypatch.setenv("KARAOKE_VERSION", "1.0")
    calls = []

    def get(url, timeout):
        calls.append(url)
        if len(calls) == 1:
            raise httpx.ConnectError("offline")
        return httpx.Response(
            200, json={"tag_name": "v2.0"}, request=httpx.Request("GET", url)
        )

    monkeypatch.setattr(update_service.httpx, "get", get)
    service = update_service.UpdateService()
    assert service.check().latest_version is None
    clock = 299
    assert not service.check().update_available
    clock = 300
    result = service.check()
    assert result.update_available
    assert result.release_url.endswith("/releases/tag/v2.0")
    assert len(calls) == 2
