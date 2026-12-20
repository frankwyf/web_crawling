import asyncio

import pytest

from web_crawling import core


@pytest.mark.parametrize('mode', ['sync', 'async'])
def test_duplicate_redirects_and_empty_documents(monkeypatch, mode):
    root = 'https://example.test'
    canonical = root + '/canonical'
    requests = []

    def fetch(url, *args, **kwargs):
        requests.append(url)
        if url == root:
            return core._FetchedPage('<main><a href="/a">a</a><a href="/b">b</a>'
                                     '<a href="/empty">empty</a><a href="/fail">fail</a></main>', root, root)
        if url in (root + '/a', root + '/b'):
            return core._FetchedPage('<main>canonical</main>', canonical, canonical)
        if url.endswith('/empty'):
            return core._FetchedPage('<script>nothing</script>', url, url)
        return None

    async def fetch_async(*args, **kwargs):
        return fetch(*args, **kwargs)

    class Session:
        def close(self):
            pass

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    monkeypatch.setattr(core, '_build_session', Session)
    monkeypatch.setattr(core.httpx, 'AsyncClient', lambda **kw: Client())
    monkeypatch.setattr(core, '_fetch_page_result', fetch)
    monkeypatch.setattr(core, '_fetch_page_result_async', fetch_async)
    monkeypatch.setattr(core, '_sitemap_candidates', lambda *args: {root + '/a'})
    docs = []
    pages, urls, _ = core.crawl_website_by_mode(root, 0, crawl_mode=mode, document_sink=docs.append)
    assert len(urls) == len(set(urls)) == 3
    assert canonical in urls and len(pages) == 3
    assert len(docs) == 2
    assert requests.count(root + '/fail') == 1
    assert core.get_last_crawl_stats()['pages_failed'] == 1


def test_async_concurrency_and_seed_guards():
    with pytest.raises(ValueError):
        asyncio.run(core.crawl_website_async('https://example.test', 0, concurrency=0))
    assert core._initial_crawl_urls('file:///a', 'quotes')[0] == ['file:///a']


def test_search_output_empty_buckets_and_unordered_words(capsys):
    index = {
        'red': [dict(Page=0, URL='https://example.test', Frequency=1, Positions=[0], Links=0)],
        'blue': [dict(Page=0, URL='https://example.test', Frequency=1, Positions=[2], Links=0)],
    }
    core.find_pages('red blue', index)
    output = capsys.readouterr().out
    assert 'term at a time' in output and 'Page 0' in output
    core.find_pages('missing missing', index)
    assert 'No pages found' in capsys.readouterr().out


def test_crawl_stats_before_first_crawl(monkeypatch):
    monkeypatch.setattr(core, 'LAST_CRAWL_STATS', None)
    assert core.get_last_crawl_stats() is None
