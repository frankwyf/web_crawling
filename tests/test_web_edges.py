import csv
import io
from concurrent.futures import ThreadPoolExecutor

import pytest

from web_crawling import webui


def index():
    return {
        'red': [dict(Page=0, URL='https://example.test/0', Frequency=2, Positions=[0, 2], Links=1),
                dict(Page=1, URL='https://example.test/1', Frequency=1, Positions=[0], Links=1)],
        'blue': [dict(Page=0, URL='https://example.test/0', Frequency=1, Positions=[1], Links=1),
                 dict(Page=1, URL='https://example.test/1', Frequency=1, Positions=[2], Links=1)],
    }


@pytest.mark.parametrize('bucket', ['all', 'conjunctive', 'term_at_a_time', 'per_word'])
@pytest.mark.parametrize('sort', ['relevance', 'frequency_desc', 'score_desc', 'page_asc', 'page_desc'])
def test_search_export_and_ui_buckets(bucket, sort):
    client = webui.create_app(index_data=index()).test_client()
    query = dict(q='red blue', bucket=bucket, sort=sort, limit=1)
    response = client.get('/api/search', query_string=query)
    assert response.status_code == 200
    assert client.get('/', query_string=query).status_code == 200
    exported = client.get('/api/export', query_string={**query, 'format': 'csv'})
    assert exported.status_code == 200
    assert next(csv.reader(io.StringIO(exported.text)))[0] == 'bucket'


@pytest.mark.parametrize(('field', 'value'), [('page', 'x'), ('page', '0'), ('page', '100001'),
                                              ('limit', 'x'), ('limit', '0'), ('limit', '201'),
                                              ('sort', 'bad'), ('bucket', 'bad')])
@pytest.mark.parametrize('route', ['/api/search', '/api/export', '/'])
def test_invalid_controls_are_rejected_or_shown_in_ui(field, value, route):
    client = webui.create_app(index_data=index()).test_client()
    response = client.get(route, query_string={'q': 'red', field: value})
    if route == '/':
        assert b'must' in response.data
    else:
        assert response.status_code == 400


def test_csv_and_links_handle_untrusted_values():
    text = webui._spreadsheet_safe_csv('=1,+2,-3,@x, safe,\tformula\n')
    row = next(csv.reader(io.StringIO(text)))
    assert row == ["'=1", "'+2", '-3', "'@x", ' safe', "'\tformula"]
    for url in ('javascript:alert(1)', 'https://user@example.test', 'https://example.test:bad', 'http://['):
        assert webui._safe_link(url) is None
    assert webui._safe_link('https://example.test/a') == 'https://example.test/a'


def test_concurrent_cache_isolation():
    app = webui.create_app(index_data=index())

    def search(_):
        with app.test_client() as client:
            return client.get('/api/search?q=red').json['meta']['cached']

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(search, range(32)))
    assert results.count(False) == 1


def test_old_logs_invalid_data_and_dashboard_csv(tmp_path):
    log = tmp_path / 'access_20261220.log'
    log.write_text('garbage\n2026-12-20 01:00:00 endpoint=/api/search status=200 '
                   'query="=formula" took_ms=bad cached=True\n'
                   '2026-12-20 01:00:01 query="unterminated\n')
    app = webui.create_app(index_data=index(), log_file_path=str(tmp_path / 'access_{date}.log'))
    client = app.test_client()
    report = client.get('/api/insights').json
    assert report['requests']['total'] == 1
    assert report['engagement']['unique_queries'] == 1
    assert "'=formula" in client.get('/api/insights/export?format=csv').text
    assert webui._load_crawl_report(tmp_path / 'missing') is None
    bad = tmp_path / 'bad.json'
    bad.write_text('{')
    assert webui._load_crawl_report(bad) is None
    assert webui._percentile([1, 2, 3], .5) == 2
    assert webui._percentile([1, 2], .5) == 1.5


def test_ui_navigation_errors_and_private_logging(monkeypatch):
    client = webui.create_app(index_data=index()).test_client()
    assert b'Next' in client.get('/', query_string=dict(q='red', limit=1)).data
    assert b'Previous' in client.get('/', query_string=dict(q='red', limit=1, page=2)).data
    assert client.get('/api/export?q=red&format=bad').status_code == 400
    assert client.get('/api/search?q=').status_code == 400
    assert webui._pagination_for_ui({'meta': {'bucket': 'conjunctive'}, 'type': 'phrase'})['total'] == 0
    assert webui._pagination_for_ui({'meta': {'bucket': 'term_at_a_time'}, 'type': 'phrase'})['total'] == 0
    assert webui._pagination_for_ui({'meta': {'bucket': 'per_word'}, 'type': 'phrase'})['total'] == 0
    assert webui._safe_link('https://example.test:bad') is None
    messages = []
    handler = object.__new__(webui.PrivateRequestHandler)
    handler.path, handler.command, handler.request_version = '/?q=private', 'GET', 'HTTP/1.1'
    monkeypatch.setattr(handler, 'log', lambda *a: messages.append(a))
    handler.log_request(200, 42)
    assert 'private' not in str(messages)


def test_dashboard_exports_and_log_variants(tmp_path):
    log = tmp_path / 'access_20261220.log'
    log.write_text('2026-12-20 01:00:00 endpoint=/api/search status=200 query="red"\n')
    assert webui._dashboard_log_files(str(log)) == [log]
    assert webui._resolve_log_path(str(tmp_path / 'plain')) == str(tmp_path / 'plain')
    client = webui.create_app(index_data=index(), log_file_path=str(tmp_path / 'access_{date}.log')).test_client()
    assert client.get('/api/insights/export?format=json').status_code == 200
    assert client.get('/api/insights/export?format=csv').status_code == 200
    assert client.get('/api/insights/export?format=wrong').status_code == 400
    assert client.get('/portfolio').status_code == 200
    assert webui._load_crawl_report(None) is None


def test_run_web_ui_uses_private_handler(monkeypatch):
    app = webui.create_app(index_data=index())
    calls = []
    monkeypatch.setattr(webui, 'create_app', lambda **kw: app)
    monkeypatch.setattr(app, 'run', lambda **kw: calls.append(kw))
    webui.run_web_ui('index', '127.0.0.1', 8000)
    assert calls[0]['request_handler'] is webui.PrivateRequestHandler


def test_remaining_web_helpers_and_single_word_ui(tmp_path):
    client = webui.create_app(index_data=index()).test_client()
    assert client.get('/', query_string={'q': 'red'}).status_code == 200
    assert client.get('/api/export?format=csv').status_code == 400
    assert webui._sort_items([{'page': 2}, {'page': 1}], 'page_desc')[0]['page'] == 2
    assert webui._sort_items([{'page': 2}, {'page': 1}], 'page_asc')[0]['page'] == 1
    assert webui._sort_items([{'score': 1}, {'score': 2}], 'score_desc')[0]['score'] == 2
    assert webui._result_sections_from_payload('x', {'type': 'single', 'results': []}) == []
    assert webui._to_json_payload('x', {'type': 'empty'}, 1, 10, 0, False, 'relevance', 'all')['results'] == []
    assert webui._to_csv_text({'type': 'phrase', 'term_at_a_time': [
        dict(page=1, url='https://example.test', frequency=1, score=1)]}).count('term_at_a_time') == 1
    log = tmp_path / 'access_20261220.log'
    log.write_text('2026-12-20 01:00:00 ignored endpoint=/api/search status=200\n')
    assert webui._dashboard_log_files(str(log)) == [log]
    assert webui._load_access_log_records(str(log))[0]['status'] == '200'


def test_log_file_variants_and_cache_eviction(tmp_path):
    log = tmp_path / 'access.log'
    log.write_text('x')
    assert webui._dashboard_log_files(str(log)) == [log]
    plain = tmp_path / 'events'
    plain.write_text('x')
    assert webui._dashboard_log_files(str(plain)) == [plain]
    cache = webui.OrderedDict()
    from threading import RLock
    lock = RLock()
    for n in range(webui._CACHE_MAX_SIZE + 1):
        webui._cached_search(f'word{n}', index(), cache, lock)
    assert len(cache) == webui._CACHE_MAX_SIZE and 'word0' not in cache


def test_sort_and_empty_result_sections():
    assert webui._sort_items([{'frequency': 1}, {'frequency': 2}], 'frequency_desc')[0]['frequency'] == 2
    assert webui._result_sections_from_payload('x', {'type': 'phrase'}) == []


def test_log_disappearing_during_read(monkeypatch, tmp_path):
    monkeypatch.setattr(webui, '_dashboard_log_files', lambda _: [tmp_path / 'gone.log'])
    assert webui._load_access_log_records('unused') == []
