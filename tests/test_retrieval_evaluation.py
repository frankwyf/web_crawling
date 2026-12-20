import json
from pathlib import Path

import pytest

from scripts import evaluate_retrieval
from web_crawling.corpus import build_snapshot, save_snapshot

FIXTURES = Path(__file__).parent / 'fixtures' / 'retrieval'


def test_comparison_reports_all_modes(monkeypatch, tmp_path):
    class Encoder:
        model_id = 'fake'
        revision = 'v1'

        def __init__(self, path):
            pass

        def __call__(self, text):
            return [1, len(text)]

    monkeypatch.setattr(evaluate_retrieval, 'LocalEncoder', Encoder)
    data = json.loads((FIXTURES / 'input.json').read_text())
    corpus = tmp_path / 'corpus.json'
    save_snapshot(corpus, build_snapshot(data['dataset_id'], data['documents']))
    report, vectors = evaluate_retrieval.run_evaluation(corpus, FIXTURES / 'labels.json', tmp_path)
    assert set(report['modes']) == {'keyword', 'semantic', 'hybrid'}
    assert report['modes']['semantic']['latency_ms']['count'] == 52
    assert report['dimension'] == vectors['dimension'] == 2
    labels = tmp_path / 'labels.json'
    labels.write_text('{"generation_id": "wrong"}')
    with pytest.raises(ValueError, match='generation'):
        evaluate_retrieval.run_evaluation(corpus, labels, tmp_path)
