import re
from urllib.parse import urljoin

import httpx

from config import settings
from services import font_cache
from tests.routes.common import authenticate_admin_client, client as client


def test_interface_fonts_are_served_locally(client):
    for path in ("/queue", "/login"):
        page = client.get(path)
        assert page.status_code == 200
        assert "fonts.googleapis.com" not in page.text
        assert "fonts.gstatic.com" not in page.text
        assert 'href="/static/fonts/ui.css?' in page.text

    stylesheet = client.get("/static/fonts/ui.css")
    assert stylesheet.status_code == 200
    assert "@font-face" in stylesheet.text
    assert ".material-symbols-outlined" in stylesheet.text
    for asset in re.findall(r"url\('\./([^']+)'\)", stylesheet.text):
        font = client.get("/static/fonts/" + asset)
        assert font.status_code == 200
        assert font.content.startswith(b"wOF2")


def test_stage_fonts_use_disk_cache_when_google_is_unavailable(client, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "cache_path", tmp_path)
    google_file = "https://fonts.gstatic.com/s/notoserifsc/v36/font.119.woff2"
    google_css = (
        "@font-face { font-family: 'Noto Serif SC'; font-weight: 700; "
        f"src: url({google_file}) format('woff2'); unicode-range: U+5531; }}"
    )
    font = b"wOF2-test"
    family = "Noto Serif SC:wght@300;400;500;700"
    calls = []
    offline = False

    def google(request):
        calls.append(str(request.url))
        if offline:
            raise httpx.ConnectError("Offline", request=request)
        if request.url.host == "fonts.googleapis.com":
            assert request.url.params["family"] == family
            assert request.url.params["display"] == "swap"
            return httpx.Response(200, headers={"Content-Type": "text/css"}, text=google_css)
        assert str(request.url) == google_file
        return httpx.Response(200, content=font)

    with httpx.Client(transport=httpx.MockTransport(google)) as upstream:
        monkeypatch.setattr(font_cache.httpx, "stream", upstream.stream)
        css_url = "/api/fonts/css"
        params = {"family": family}
        assert client.get(css_url, params=params).status_code == 403
        assert calls == []
        authenticate_admin_client(client)
        assert client.get("/api/fonts/files/other/font.woff2").status_code == 404
        assert calls == []

        stylesheet = client.get(css_url, params=params)
        assert stylesheet.status_code == 200
        assert stylesheet.headers["content-type"].startswith("text/css")
        assert "font-weight: 700" in stylesheet.text
        assert "unicode-range: U+5531" in stylesheet.text
        assert f"url({google_file})" in stylesheet.text
        assert len(calls) == 1
        asset = "./files/s/notoserifsc/v36/font.119.woff2"
        assert f"url('{asset}')" in stylesheet.text
        font_url = urljoin(str(stylesheet.url), asset)
        response = client.get(font_url)
        assert response.status_code == 200
        assert response.headers["content-type"] == "font/woff2"
        assert response.content == font
        assert calls[-1] == google_file
        assert len(calls) == 2
        assert len(list((tmp_path / "google-fonts").iterdir())) == 2

        offline = True
        assert client.get(css_url, params=params).content == stylesheet.content
        assert client.get(font_url).content == font
        assert len(calls) == 2
        assert client.get(css_url, params={"family": "Uncached"}).status_code == 502
        assert client.get(font_url.replace("119", "120")).status_code == 502
        assert len(list((tmp_path / "google-fonts").iterdir())) == 2
