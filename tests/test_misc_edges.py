import json

import pytest

from web_crawling import benchmark, webui
from web_crawling.storage import IndexFormatError, validate_index


def test_benchmark_bad_history_and_arguments(tmp_path):
    history = tmp_path / 'history'
    history.write_text('\ninvalid\n' + json.dumps({'metrics': {'avg_ms': 0}}) + '\n')
    assert benchmark.load_benchmark_history(history) == [{'metrics': {'avg_ms': 0}}]
    with pytest.raises(ValueError, match='runs'):
        benchmark.run_benchmark_suite('unused', runs=0)
    with pytest.raises(ValueError, match='queries'):
        benchmark.run_benchmark_suite('unused', queries=[' '])
    assert benchmark._result_count({'type': 'empty'}) == 0


def test_invalid_index_postings_and_legacy_web_index():
    with pytest.raises(IndexFormatError):
        validate_index({'x': [None]})
    app = webui.create_app()
    assert app.test_client().get('/health').status_code == 200


def test_logs_and_empty_dashboard_helpers(tmp_path):
    assert webui._resolve_log_path(None) is None
    assert webui._resolve_log_path(str(tmp_path / 'plain')) == str(tmp_path / 'plain')
    assert webui._dashboard_log_files(None) == []
    assert webui._load_access_log_records(None) == []
    assert webui._parse_access_log_line('bad') is None
    assert webui._parse_access_log_line('2026-12-20 01:00:00 ignored key=value')['key'] == 'value'
    assert webui._safe_int('bad') == 0
    assert webui._safe_float('bad') == 0
    assert webui._percentile([], .5) == 0
    assert webui._percentile([4], .5) == 4
    assert webui._performance_series([]) == []
    assert webui._performance_series([{'timestamp': '12:00:00', 'metrics': {'avg_ms': 2}}])[0]['avg_ms'] == 2


def test_benchmark_regression_and_unusable_history(monkeypatch, tmp_path):
    history = tmp_path / 'history.jsonl'
    history.write_text('{"metrics":{"avg_ms":0.000001}}\n')
    monkeypatch.setattr(benchmark, 'load_index_json', lambda _: {})
    monkeypatch.setattr(benchmark, 'search_query', lambda *a: {'type': 'empty'})
    clock = iter([0, 0, .01, .02])
    monkeypatch.setattr(benchmark.time, 'perf_counter', lambda: next(clock))
    report = benchmark.run_benchmark_suite('unused', history, runs=1, queries=['q'])
    assert report['regression_detected']
    history.write_text('{"metrics":{"avg_ms":"unknown"}}\n')
    clock = iter([0, 0, .01, .02])
    assert not benchmark.run_benchmark_suite('unused', history, runs=1, queries=['q'])['regression_detected']
