import asyncio
from io import BytesIO

import httpx
import pytest
import requests
from requests.adapters import BaseAdapter

from web_crawling import core
from web_crawling.crawl_policy import ACTIVE_POLICY, CrawlBudget, CrawlPolicy, PolicyDenied, retry_delay


class FixtureAdapter(BaseAdapter):
    def __init__(self, responses):
        self.responses = responses
        self.sent = []

    def send(self, request, **kwargs):
        self.sent.append(request.url)
        status, headers, body = self.responses[request.url]
        response = requests.Response()
        response.status_code = status
        response.headers.update(headers)
        response.url = request.url
        response.raw = BytesIO(body)
        response.encoding = 'utf-8'
        return response

    def close(self):
        pass


def test_sync_robots_redirect_and_body_limits():
    base = 'https://example.com'
    adapter = FixtureAdapter({
        base + '/robots.txt': (200, {}, b'User-agent: PortfolioWebCrawler\nDisallow: /private'),
        base + '/': (302, {'Location': '/private'}, b''),
        base + '/big': (200, {}, b'x' * 20),
    })
    session = core.CrawlerSession()
    session.mount('https://', adapter)
    budget = CrawlBudget(CrawlPolicy(html_bytes=10), 0)
    token = ACTIVE_POLICY.set(budget)
    try:
        assert core._fetch_page_result(base + '/', 0, session) is None
        assert core._fetch_page_result(base + '/big', 0, session) is None
    finally:
        ACTIVE_POLICY.reset(token)
        session.close()
    assert adapter.sent == [base + '/robots.txt', base + '/', base + '/big']
    assert budget.attempts == 3
    assert budget.denials >= 1


def test_async_robots_retry_and_budget():
    sent = []

    def handle(request):
        sent.append(request.url.path)
        if request.url.path == '/robots.txt':
            return httpx.Response(404)
        return httpx.Response(503, headers={'Retry-After': '1000'})

    async def run():
        budget = CrawlBudget(CrawlPolicy(max_seconds=1), 0)
        token = ACTIVE_POLICY.set(budget)
        try:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                assert await core._fetch_page_result_async('https://example.com/', 0, client) is None
        finally:
            ACTIVE_POLICY.reset(token)
        return budget

    budget = asyncio.run(run())
    assert sent == ['/robots.txt', '/']
    assert budget.attempts == 2
    assert budget.denials == 1


def test_policy_limits_and_retry_after():
    with pytest.raises(ValueError):
        CrawlPolicy(max_requests=0)
    budget = CrawlBudget(CrawlPolicy(max_requests=1), 0)
    budget.reserve()
    with pytest.raises(PolicyDenied):
        budget.reserve()
    assert retry_delay('10') == 10
    assert retry_delay('not a date') == 0
    assert retry_delay('Thu, 01 Jan 1970 00:00:10 GMT', now=3) == 7


def test_robots_unavailable_fails_closed():
    budget = CrawlBudget(CrawlPolicy(), 0)
    budget.remember_robots('https://example.com', 503, '')
    with pytest.raises(PolicyDenied):
        budget.robots_allowed('https://example.com/')


def test_robots_specificity_wildcards_and_encoding():
    budget = CrawlBudget(CrawlPolicy(), 0)
    origin = 'https://example.com'
    budget.remember_robots(origin, 200, """
User-agent: *
Disallow: /
User-agent: PortfolioWebCrawler
Disallow: /private
Allow: /private/public
Disallow: /*.pdf$
Disallow: /caf%C3%A9
Allow: /same
Disallow: /same
""")
    for path in ('/private/secret', '/file.pdf', '/café'):
        with pytest.raises(PolicyDenied):
            budget.robots_allowed(origin + path)
    for path in ('/public', '/private/public', '/file.pdf?view=1', '/same'):
        budget.robots_allowed(origin + path)


@pytest.mark.parametrize('mode', ['sync', 'async'])
def test_full_crawl_obeys_robots_and_collects_documents(monkeypatch, mode):
    sent = []
    base = 'https://example.com'
    bodies = {
        '/robots.txt': ('text/plain', 'User-agent: *\nDisallow: /private'),
        '/': ('text/html', '<title>Home</title><main>Public <a href="/private">private</a>'
                           '<a href="/open">open</a><script>secret</script></main>'),
        '/open': ('text/html', '<title>Open</title><main>Useful content</main>'),
    }

    class Adapter(BaseAdapter):
        def send(self, request, **kwargs):
            from urllib.parse import urlsplit

            path = urlsplit(request.url).path
            sent.append(path)
            content_type, body = bodies[path]
            response = requests.Response()
            response.status_code = 200
            response.url = request.url
            response.headers['Content-Type'] = content_type
            response.raw = BytesIO(body.encode())
            response.encoding = 'utf-8'
            return response

        def close(self):
            pass

    if mode == 'sync':
        def session():
            result = core.CrawlerSession()
            result.mount('https://', Adapter())
            return result
        monkeypatch.setattr(core, '_build_session', session)
    else:
        original = httpx.AsyncClient

        def handle(request):
            path = request.url.path
            sent.append(path)
            content_type, body = bodies[path]
            return httpx.Response(200, headers={'Content-Type': content_type}, text=body)

        monkeypatch.setattr(core.httpx, 'AsyncClient',
                            lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    documents = []
    pages, urls, _ = core.crawl_website_by_mode(
        base, 0, max_pages=5, include_sitemap=False, crawl_mode=mode, document_sink=documents.append,
    )
    assert set(urls) == {base, base + '/open'}
    assert len(pages) == len(documents) == 2
    assert '/private' not in sent
    assert sent.count('/robots.txt') == 1
    assert core.get_last_crawl_stats()['request_attempts'] == 3
    assert core.get_last_crawl_stats()['policy_denials'] == 1
    assert 'secret' not in documents[0]['text']
