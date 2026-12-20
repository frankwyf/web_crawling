from types import SimpleNamespace

import httpx
import pytest

from web_crawling import core


class RecordingSession:
    def __init__(self, redirects):
        self.redirects = redirects
        self.sent = []

    def get(self, url, **kwargs):
        self.sent.append(url)
        target = self.redirects.get(url)
        if target and kwargs.get("allow_redirects", True):
            self.sent.append(target)
            url = target
            target = None
        return SimpleNamespace(
            url=url,
            status_code=302 if target else 200,
            headers={"Location": target} if target else {},
            text="<urlset></urlset>",
            raise_for_status=lambda: None,
            close=lambda: None,
        )


@pytest.mark.parametrize("target", [
    "http://example.com/path",
    "https://example.com:8443/path",
    "https://user@example.com/path",
    "https://example.com:invalid/path",
    "file:///local",
    "//other.example/path",
])
def test_redirect_rejects_invalid_target_before_send(target):
    url = "https://example.com/start"
    session = RecordingSession({url: target})
    assert core._fetch_page_result(url, 0, session) is None
    assert session.sent == [url]


def test_sync_redirect_resolves_relative_and_rejects_loop():
    url = "https://example.com/start"
    next_url = "https://example.com/next"
    session = RecordingSession({url: "/next", next_url: "/start"})
    assert core._fetch_page_result(url, 0, session) is None
    assert session.sent == [url, next_url]


def test_redirect_limit_bounds_actual_requests():
    urls = [f"https://example.com/{number}" for number in range(9)]
    session = RecordingSession(dict(zip(urls, urls[1:])))
    assert core._fetch_page_result(urls[0], 0, session) is None
    assert session.sent == urls[:core.MAX_REDIRECTS + 1]


def test_async_relative_redirect_uses_final_url():
    import asyncio

    sent = []

    def handle(request):
        sent.append(str(request.url))
        if request.url.path == "/start":
            return httpx.Response(302, headers={"Location": "/docs/page?part=2"})
        return httpx.Response(200, text="<title>Page</title>")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            return await core._fetch_page_result_async("https://example.com/start", 0, client)

    result = asyncio.run(run())
    assert result.resolution_url == "https://example.com/docs/page?part=2"
    assert sent == ["https://example.com/start", "https://example.com/docs/page?part=2"]


@pytest.mark.parametrize("entry", ["page", "sitemap"])
def test_sync_never_sends_cross_origin_redirect(entry):
    url = "https://example.com/" if entry == "page" else "https://example.com/sitemap.xml"
    session = RecordingSession({url: "https://other.example/landing"})
    if entry == "page":
        assert core._fetch_page_result(url, 0, session) is None
    else:
        assert core._sitemap_candidates("https://example.com", session) == set()
    assert session.sent == [url]


def test_async_never_sends_cross_origin_redirect():
    import asyncio

    sent = []

    def handle(request):
        sent.append(str(request.url))
        return httpx.Response(302, headers={"Location": "https://other.example/landing"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            return await core._fetch_page_result_async("https://example.com/", 0, client)

    assert asyncio.run(run()) is None
    assert sent == ["https://example.com/"]
