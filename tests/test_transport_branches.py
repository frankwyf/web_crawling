import asyncio
from io import BytesIO

import httpx
import pytest
import requests
from requests.adapters import BaseAdapter

from web_crawling import core
from web_crawling.crawl_policy import ACTIVE_POLICY, CrawlBudget, CrawlPolicy


def test_session_configuration_and_redirects():
    class Adapter(BaseAdapter):
        def send(self, request, **kwargs):
            response = requests.Response()
            response.url = request.url
            response.status_code = 302 if request.url.endswith('/start') else 200
            response.headers['Location'] = '/end'
            response.raw = BytesIO(b'<p>done</p>')
            return response

        def close(self):
            pass

    with core._build_session() as session:
        assert not session.trust_env
        session.mount('https://', Adapter())
        assert core.fetch_page('https://example.test/start', 0, session) == '<p>done</p>'


def test_retry_after_redirect_and_read_budget():
    class Session:
        def __init__(self):
            self.calls = []

        def get(self, url, **kwargs):
            self.calls.append(url)
            response = requests.Response()
            response.url = url
            response.status_code = (503 if len(self.calls) == 1 else
                                    302 if url.endswith('/start') else 200)
            response.headers.update({'Retry-After': '1000', 'Location': '/end'})
            response.raw = BytesIO(b'body')
            return response

    budget = CrawlBudget(CrawlPolicy(max_seconds=1), 0)
    budget.remember_robots('https://example.test', 404, '')
    token = ACTIVE_POLICY.set(budget)
    try:
        assert core._fetch_page_result('https://example.test/start', 0, Session()) is None
        assert budget.attempts == 1
    finally:
        ACTIVE_POLICY.reset(token)


def test_async_retry_and_redirect_success(monkeypatch):
    async def run():
        calls = []

        def handler(request):
            calls.append(request.url.path)
            if len(calls) == 1:
                return httpx.Response(503, headers={'Retry-After': '1'})
            if request.url.path == '/start':
                return httpx.Response(302, headers={'Location': '/end'})
            return httpx.Response(200, text='body', headers={'Content-Type': 'text/html'})

        budget = CrawlBudget(CrawlPolicy(), 0)

        async def wait(delay=0):
            budget.reserve()

        monkeypatch.setattr(budget, 'wait_async', wait)
        budget.remember_robots('https://example.test', 404, '')
        token = ACTIVE_POLICY.set(budget)
        try:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                result = await core._fetch_page_result_async('https://example.test/start', 0, client)
                assert result.html == 'body'
        finally:
            ACTIVE_POLICY.reset(token)
        assert calls == ['/start', '/start', '/end']

    asyncio.run(run())


def test_sitemap_stream_validation():
    class Session:
        def get(self, url, **kwargs):
            response = requests.Response()
            response.status_code = 200
            response.url = url
            response.headers['Content-Type'] = 'application/xml'
            response.raw = BytesIO(b'<urlset><url><loc>https://example.test/page</loc></url></urlset>')
            response.encoding = 'utf-8'
            return response

    budget = CrawlBudget(CrawlPolicy(), 0)
    budget.remember_robots('https://example.test', 404, '')
    token = ACTIVE_POLICY.set(budget)
    try:
        assert core._sitemap_candidates('https://example.test', Session()) == {'https://example.test/page'}
    finally:
        ACTIVE_POLICY.reset(token)


def test_redirect_rejects_missing_location_and_invalid_initial_urls():
    response = requests.Response()
    response.status_code = 302
    with pytest.raises(ValueError):
        core._redirect_target('https://example.test', 'https://example.test', response, set())
    with pytest.raises(ValueError):
        core._request_sync('file:///tmp/a', None)
    with pytest.raises(ValueError):
        asyncio.run(core._request_async('file:///tmp/a', None))


def test_sync_retry_and_redirect_success(monkeypatch):
    class Session:
        def __init__(self):
            self.calls = []

        def get(self, url, **kwargs):
            self.calls.append(url)
            response = requests.Response()
            response.url = url
            response.status_code = 503 if len(self.calls) == 1 else 302 if url.endswith('/start') else 200
            response.headers.update({'Location': '/end', 'Retry-After': '1'})
            response.raw = BytesIO(b'body')
            response.encoding = 'utf-8'
            return response

    budget = CrawlBudget(CrawlPolicy(), 0)
    budget.remember_robots('https://example.test', 404, '')
    monkeypatch.setattr(budget, 'wait', lambda delay=0: None)
    session = Session()
    token = ACTIVE_POLICY.set(budget)
    try:
        assert core._fetch_page_result('https://example.test/start', 0, session).html == 'body'
    finally:
        ACTIVE_POLICY.reset(token)
    assert session.calls == ['https://example.test/start'] * 2 + ['https://example.test/end']


def test_session_redirect_handler_delegates_for_explicit_redirects():
    # Exercise the public requests API with an in-memory adapter.
    class Adapter(BaseAdapter):
        def send(self, request, **kwargs):
            response = requests.Response()
            response.url = request.url
            response.request = request
            response.status_code = 302 if request.url.endswith('/start') else 200
            response.headers['Location'] = '/end'
            response.raw = BytesIO(b'body')
            return response

        def close(self):
            pass

    with core._build_session() as session:
        session.mount('https://', Adapter())
        response = session.get('https://example.test/start', allow_redirects=True)
        assert response.url == 'https://example.test/end'
        response.close()


def test_async_decoded_body_limit_and_deadline():
    async def run():
        budget = CrawlBudget(CrawlPolicy(html_bytes=4), 0)
        budget.remember_robots('https://example.test', 404, '')
        token = ACTIVE_POLICY.set(budget)
        try:
            def handle(request):
                return httpx.Response(200, content=b'123456789', headers={'Content-Type': 'text/html'})

            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                assert await core._fetch_page_result_async('https://example.test/', 0, client) is None
            assert budget.denials == 1
        finally:
            ACTIVE_POLICY.reset(token)

    asyncio.run(run())


def test_sync_standalone_and_invalid_links(monkeypatch):
    class Session:
        closed = False

        def get(self, url, **kwargs):
            response = requests.Response()
            response.url = url
            response.status_code = 200
            response.raw = BytesIO(b'<p>body</p>')
            response.encoding = 'utf-8'
            return response

        def close(self):
            self.closed = True

    session = Session()
    monkeypatch.setattr(core, '_build_session', lambda: session)
    assert core.fetch_page('https://example.test/', 0) == '<p>body</p>'
    assert session.closed
    assert core._extract_internal_links('<a href="#fragment">x</a><a href="file:///a">x</a>',
                                        'https://example.test', 'https://example.test') == set()


def test_invalid_initial_sitemap_and_empty_location():
    assert core._sitemap_candidates('file:///a', None) == set()
    response = requests.Response()
    response.status_code = 302
    response.headers['Location'] = 'https://other.test/'
    with pytest.raises(ValueError):
        core._redirect_target('https://example.test', 'https://example.test/', response, {'https://example.test/'})


def test_bounded_streams_and_nonbudget_compatibility():
    class Response:
        encoding = 'utf-8'

        def iter_content(self, **kw):
            yield b'abc'
            yield b'def'

        async def aiter_bytes(self, **kw):
            yield b'abc'
            yield b'def'

    response = Response()
    with pytest.raises(ValueError, match='byte budget'):
        core._read_sync(response, 4, None)
    with pytest.raises(ValueError, match='byte budget'):
        asyncio.run(core._read_async(response, 4, None))
    assert core._read_sync(response, 6, None) == 'abcdef'
    assert asyncio.run(core._read_async(response, 6, None)) == 'abcdef'
    with pytest.raises(ValueError, match='content type'):
        core._check_content_type(httpx.Response(200, headers={'Content-Type': 'image/png'}), {'text/html'}, None)


def test_legacy_async_fetch_delay(monkeypatch):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, text='body'))) as client:
            assert await core.fetch_page_async('https://example.test/', 0.001, client) == 'body'

    asyncio.run(run())


def test_empty_and_invalid_sitemap_entries(monkeypatch):
    class Session:
        def get(self, url, **kwargs):
            response = requests.Response()
            response.url = url
            response.status_code = 200
            response._content = (b'<urlset><url><loc/></url><url><loc>file:///a</loc></url>'
                                 b'<url><loc>https://example.test/ok</loc></url></urlset>')
            return response

    assert core._sitemap_candidates('https://example.test', Session()) == {'https://example.test/ok'}


@pytest.mark.parametrize('asynchronous', [False, True])
def test_stream_deadline_stops_reading(asynchronous):
    class Response:
        encoding = 'utf-8'

        def iter_content(self, **kw):
            yield b'body'

        async def aiter_bytes(self, **kw):
            yield b'body'

    budget = CrawlBudget(CrawlPolicy(), 0)
    budget.deadline = 0
    with pytest.raises(ValueError, match='time budget'):
        if asynchronous:
            asyncio.run(core._read_async(Response(), 100, budget))
        else:
            core._read_sync(Response(), 100, budget)
    assert budget.denials == 1


def test_sync_sitemap_http_error_and_missing_content():
    class Session:
        def get(self, url, **kwargs):
            response = requests.Response()
            response.url, response.status_code = url, 404
            response.raw = BytesIO(b'')
            return response

    assert core._sitemap_candidates('https://example.test', Session()) == set()


def test_legacy_invalid_final_url_is_discarded(monkeypatch):
    class Session:
        def get(self, url, **kwargs):
            response = requests.Response()
            response.url, response.status_code = url, 200
            response.raw = BytesIO(b'body')
            return response

    monkeypatch.setattr(core, '_normalize_url', lambda *args: None)
    assert core._fetch_page_result('https://example.test/', 0, Session()) is None

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, text='body'))) as client:
            assert await core._fetch_page_result_async('https://example.test/', 0, client) is None

    asyncio.run(run())
