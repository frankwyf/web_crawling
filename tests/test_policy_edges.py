import asyncio

import httpx
import pytest
import requests

from web_crawling import core
from web_crawling.crawl_policy import (
    ACTIVE_POLICY,
    CrawlBudget,
    CrawlPolicy,
    PolicyDenied,
    _matches_pattern,
    origin_url,
    retry_delay,
)


@pytest.mark.parametrize(('pattern', 'path', 'expected'), [
    ('/a*b*c$', '/a/x/b/y/c', True), ('/a*b*c$', '/a/x/c', False),
    ('/a*b', '/a/x/b/z', True), ('/a$', '/a', True), ('/a$', '/ab', False),
    ('/a*b$', '/a/b/b', True), ('/x', '/a', False),
])
def test_robots_patterns(pattern, path, expected):
    assert _matches_pattern(pattern, path) is expected


def test_origin_and_invalid_retry():
    assert origin_url('https://[::1]:443/path') == 'https://[::1]'
    assert origin_url('http://EXAMPLE.test:8080/path') == 'http://example.test:8080'
    assert retry_delay(None) == 0


def test_budget_deadline_and_content_types(monkeypatch):
    budget = CrawlBudget(CrawlPolicy(), 0)
    budget.deadline = 0
    with pytest.raises(PolicyDenied):
        budget.check_time()
    with pytest.raises(PolicyDenied):
        core._check_content_type(httpx.Response(200, headers={'Content-Type': 'image/png'}), {'text/html'}, budget)
    assert budget.denials == 2


def test_sync_transient_error_retries(monkeypatch):
    class Session:
        calls = 0

        def get(self, url, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise requests.ConnectionError('temporary')
            return requests.Response()

    budget = CrawlBudget(CrawlPolicy(), 0)
    monkeypatch.setattr(budget, 'wait', lambda delay=0: None)
    budget.remember_robots('https://example.test', 404, '')
    session = Session()
    token = ACTIVE_POLICY.set(budget)
    try:
        # A valid final response is needed for origin validation.
        original = session.get

        def get(url, **kwargs):
            response = original(url, **kwargs)
            response.url = url
            response.status_code = 200
            return response

        session.get = get
        assert core._request_sync('https://example.test/', session).status_code == 200
        assert session.calls == 2
    finally:
        ACTIVE_POLICY.reset(token)


def test_async_transient_error_retries(monkeypatch):
    async def run():
        calls = []

        def handler(request):
            calls.append(request)
            if len(calls) == 1:
                raise httpx.ConnectError('temporary', request=request)
            return httpx.Response(200)

        budget = CrawlBudget(CrawlPolicy(), 0)

        async def wait(delay=0):
            pass

        monkeypatch.setattr(budget, 'wait_async', wait)
        budget.remember_robots('https://example.test', 404, '')
        token = ACTIVE_POLICY.set(budget)
        try:
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                response = await core._request_async('https://example.test/', client)
                assert response.status_code == 200
                await response.aclose()
        finally:
            ACTIVE_POLICY.reset(token)
        assert len(calls) == 2

    asyncio.run(run())


def test_robots_groups_ignore_unrelated_and_merge_matching_groups():
    budget = CrawlBudget(CrawlPolicy(), 0)
    budget.remember_robots('https://example.test', 200, """
Disallow: /orphan
User-agent: OtherBot
Disallow: /
User-agent: PortfolioWebCrawler
Disallow: /one
User-agent: PortfolioWebCrawler
Disallow: /two
Disallow:
""")
    budget.robots_allowed('https://example.test/public')
    for path in ('/one', '/two'):
        with pytest.raises(PolicyDenied):
            budget.robots_allowed('https://example.test' + path)
