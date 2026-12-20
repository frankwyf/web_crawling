import pytest

from scripts import evaluate_kubernetes as evaluation
from web_crawling.corpus import validate_snapshot


def test_section_labels_match_normalized_document_ids(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluation, 'CASES', [
        ('sample', 'A heading', 'English query', '中文查询'),
        ('sample', 'Other heading', 'Other query', '另一个查询'),
    ])
    (tmp_path / 'sample.md').write_text('## A heading\nFirst body.\n## Other heading\nSecond body.\n')
    snapshot, labels = evaluation.sections(tmp_path)
    validate_snapshot(snapshot)
    ids = {doc['id'] for doc in snapshot['documents']}
    assert all(set(relevant) <= ids for relevant in labels['qrels'].values())
    assert len(labels['queries']) == 6


def test_missing_heading_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluation, 'CASES', [('sample', 'Missing', 'query', '查询')])
    (tmp_path / 'sample.md').write_text('## Other\nText.\n')
    with pytest.raises(ValueError, match='Expected one section'):
        evaluation.sections(tmp_path)
