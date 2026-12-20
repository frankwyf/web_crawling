import asyncio
from io import BytesIO

import httpx
import pytest
import requests

from web_crawling import core
from web_crawling.crawl_policy import ACTIVE_POLICY, CrawlBudget, CrawlPolicy, PolicyDenied


def test_url_validation_and_empty_documents():
    for url in ('', '#fragment', 'https://[', 'https://example.test:bad', 'https://user@example.test', 'file:///a'):
        assert core._normalize_url('https://example.test', url) is None
    assert not core._allowed_request_url('https://example.test', 'https://[')
    assert not core._allowed_request_url('https://example.test', 'https://example.test:bad')
    assert core._document_record('<script>secret</script>', 'https://example.test') is None
    with pytest.raises(ValueError, match='profile'):
        core.extract_text('x', 'invalid')
    with pytest.raises(ValueError, match='No pages'):
        core.build_index([], 'unused', [], [])
    with pytest.raises(ValueError, match='equal lengths'):
        core.build_index([['a']], 'unused', [], [])


def test_sync_stream_limits_and_http_errors():
    class Session:
        def __init__(self, status, url='https://example.test/', content_type='text/html'):
            self.status, self.url, self.content_type = status, url, content_type

        def get(self, url, **kwargs):
            response = requests.Response()
            response.status_code = self.status
            response.url = self.url
            response.headers['Content-Type'] = self.content_type
            response.raw = BytesIO(b'x' * 32)
            response.encoding = 'utf-8'
            return response

    budget = CrawlBudget(CrawlPolicy(html_bytes=8, max_retries=0), 0)
    budget.remember_robots('https://example.test', 404, '')
    token = ACTIVE_POLICY.set(budget)
    try:
        assert core._fetch_page_result('https://example.test/', 0, Session(200)) is None
        assert core._fetch_page_result('https://example.test/', 0, Session(200, content_type='image/png')) is None
        assert core._fetch_page_result('https://example.test/', 0, Session(404)) is None
        assert core._fetch_page_result('https://example.test/', 0, Session(200, 'https://other.test')) is None
    finally:
        ACTIVE_POLICY.reset(token)
    assert budget.denials == 2


def test_async_stream_limits_and_errors():
    async def run():
        budget = CrawlBudget(CrawlPolicy(html_bytes=8, max_retries=0), 0)
        budget.remember_robots('https://example.test', 404, '')
        token = ACTIVE_POLICY.set(budget)
        try:
            def handle(request):
                path = request.url.path
                if path == '/error':
                    return httpx.Response(404)
                if path == '/redirect':
                    return httpx.Response(302, headers={'Location': 'https://other.test/'})
                if path == '/type':
                    return httpx.Response(200, headers={'Content-Type': 'image/png'})
                return httpx.Response(200, text='x' * 32)

            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                for path in ('/big', '/error', '/redirect', '/type'):
                    assert await core._fetch_page_result_async('https://example.test' + path, 0, client) is None
                assert await core.fetch_page_async('https://example.test/big', 0, client) is None
        finally:
            ACTIVE_POLICY.reset(token)

    asyncio.run(run())


def test_policy_denies_missing_robots_and_exhausted_time():
    budget = CrawlBudget(CrawlPolicy(), 0)
    with pytest.raises(PolicyDenied):
        budget.robots_allowed('https://example.test/')
    budget.deadline = 0
    with pytest.raises(PolicyDenied):
        budget.check_time()


def test_robots_failure_and_sitemap_parsing_are_closed():
    class Session:
        def get(self, *args, **kwargs):
            raise requests.ConnectionError('offline')

    budget = CrawlBudget(CrawlPolicy(max_retries=0), 0)
    token = ACTIVE_POLICY.set(budget)
    try:
        assert core._sitemap_candidates('https://example.test', Session()) == set()
        assert budget.denials == 1
        assert core._fetch_page_result('https://example.test/', 0, Session()) is None
    finally:
        ACTIVE_POLICY.reset(token)


def test_async_robots_failure_is_cached():
    async def run():
        calls = []

        def fail(request):
            calls.append(request.url.path)
            raise httpx.ConnectError('offline', request=request)

        budget = CrawlBudget(CrawlPolicy(max_retries=0), 0)
        token = ACTIVE_POLICY.set(budget)
        try:
            async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
                for _ in range(2):
                    assert await core._fetch_page_result_async('https://example.test/', 0, client) is None
        finally:
            ACTIVE_POLICY.reset(token)
        assert calls == ['/robots.txt']

    asyncio.run(run())


def test_crawl_entry_guards_and_legacy_wrappers(monkeypatch):
    with pytest.raises(ValueError, match='concurrency'):
        asyncio.run(core.crawl_website_async('https://example.test', 0, concurrency=0))
    monkeypatch.setattr(core, 'httpx', None)
    with pytest.raises(RuntimeError, match='httpx'):
        asyncio.run(core.crawl_website_async('https://example.test', 0))
    monkeypatch.setattr(core, '_fetch_page_result', lambda *a, **kw: core._FetchedPage('body', 'url', 'url'))
    assert core.fetch_page('https://example.test', 0, object()) == 'body'
    monkeypatch.setattr(core, '_fetch_page_result', lambda *a, **kw: None)
    assert core.fetch_page('https://example.test', 0, object()) is None


def test_index_build_counts_and_query_output(tmp_path, capsys):
    index = core.build_index([['red', 'blue', 'red'], ['red']], tmp_path / 'index.json',
                             ['https://example.test/1', 'https://example.test/2'], [1, 0])
    assert index['red'][0]['Positions'] == [0, 2]
    assert core.load_index_json(tmp_path / 'index.json') == index
    core.find_pages('red', index)
    core.find_pages('red blue', index)
    assert 'Page 0' in capsys.readouterr().out


def test_quotes_and_generic_document_extraction():
    html = """<title>Title</title><p class="copyright">Copyright</p>
    <div class="tags">Tags: <a>science</a></div><span>by Writer</span>
    <span class="text">A quote</span><small class="author">Writer</small>
    <div class="author-description">Biography</div><h3 class="author-title">Author</h3>
    <span class="author-born-date">1900</span><span class="author-born-location">Earth</span>
    <strong>Strong</strong><h2>Header</h2><p class="text-muted">Footer</p><label>Login</label>"""
    words, _ = core.extract_text(html, 'quotes')
    assert {'quote', 'writer', 'biography', 'copyright', 'science', 'login'} <= set(words)
    assert core._document_record('<title>Only title</title>', 'https://example.test') is None


def test_async_missing_result_wrapper(monkeypatch):
    async def missing(*args):
        return None

    monkeypatch.setattr(core, '_fetch_page_result_async', missing)
    assert asyncio.run(core.fetch_page_async('https://example.test', 0, None)) is None
