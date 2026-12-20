import asyncio
import threading

import pytest

from web_crawling import core
from web_crawling.crawl_policy import ACTIVE_POLICY, CrawlPolicy


def test_seed_queue_is_bounded():
    root = 'https://example.test'
    seeds, count = core._initial_crawl_urls(root, 'quotes', {root + '/a', root + '/b'}, max_pending=1)
    assert seeds == [root] and count == 0
    seeds, count = core._initial_crawl_urls(root, 'generic', {root + '/a', root + '/b'}, max_pending=2)
    assert seeds == [root, root + '/a'] and count == 1


@pytest.mark.parametrize('mode', ['sync', 'async'])
def test_crawl_stops_at_request_budget(monkeypatch, mode):
    root = 'https://example.test'
    calls = []

    def fetch(url, *args, **kwargs):
        calls.append(url)
        ACTIVE_POLICY.get().reserve()
        return core._FetchedPage('<main><a href="/next">next</a></main>', url, url)

    async def fetch_async(*args, **kwargs):
        return fetch(*args, **kwargs)

    monkeypatch.setattr(core, '_fetch_page_result', fetch)
    monkeypatch.setattr(core, '_fetch_page_result_async', fetch_async)
    _, urls, _ = core.crawl_website_by_mode(root, 0, crawl_mode=mode, include_sitemap=False,
                                             policy=CrawlPolicy(max_requests=1))
    assert calls == urls == [root]
    assert core.get_last_crawl_stats()['request_attempts'] == 1


def test_sync_closes_session_on_sink_error(monkeypatch):
    closed = []

    class Session:
        def close(self):
            closed.append(True)

    def fail(_):
        raise RuntimeError('sink failed')

    root = 'https://example.test'
    monkeypatch.setattr(core, '_build_session', Session)
    monkeypatch.setattr(core, '_fetch_page_result', lambda *a, **kw: core._FetchedPage(
        '<title>Home</title><main>content</main>', root, root))
    with pytest.raises(RuntimeError, match='sink failed'):
        core.crawl_website(root, 0, include_sitemap=False, document_sink=fail)
    assert closed == [True]


def test_async_sitemap_runs_off_event_loop_and_closes_on_error(monkeypatch):
    closed = []
    loop_thread = threading.get_ident()
    worker_threads = []

    class Session:
        def close(self):
            closed.append(True)

    def fail(*args):
        worker_threads.append(threading.get_ident())
        raise RuntimeError('sitemap failed')

    monkeypatch.setattr(core, '_build_session', Session)
    monkeypatch.setattr(core, '_sitemap_candidates', fail)
    with pytest.raises(RuntimeError, match='sitemap failed'):
        asyncio.run(core.crawl_website_async('https://example.test', 0))
    assert closed == [True] and worker_threads[0] != loop_thread
