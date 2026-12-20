from copy import deepcopy

import pytest

from web_crawling import corpus


def records():
    return [dict(url='https://example.test/a', title='Alpha', text='Alpha body', fetched_at='2026-01-01T00:00:00Z'),
            dict(url='https://example.test/b', title='Beta', text='Beta body', fetched_at='2026-01-01T00:00:00Z')]


def snapshot():
    return corpus.build_snapshot('test', records())


@pytest.mark.parametrize('change', [
    {'text': ''}, {'title': None}, {'fetched_at': '2026-01-01'}, {'fetched_at': 'invalid'},
    {'url': 'https://example.test:invalid/a'}, {'url': 'https://user@example.test/a'},
])
def test_invalid_records(change):
    row = {**records()[0], **change}
    with pytest.raises(ValueError):
        corpus.build_snapshot('test', [row])


def test_conflicts_schema_and_limits(monkeypatch):
    with pytest.raises(ValueError, match='dataset'):
        corpus.build_snapshot('', records())
    rows = records()
    with pytest.raises(ValueError, match='Conflicting'):
        corpus.build_snapshot('test', [rows[0], {**rows[0], 'text': 'different'}])
    with pytest.raises(ValueError, match='schema'):
        corpus.validate_snapshot({'schema': 100})
    with pytest.raises(ValueError):
        corpus.retrieve(snapshot(), 'a', 'unknown')
    with pytest.raises(ValueError):
        corpus.retrieve(snapshot(), 'a', limit=0)
    with pytest.raises(ValueError, match='pinned'):
        corpus.build_vectors(snapshot(), lambda _: [1], '', '')
    with pytest.raises(ValueError, match='dimensions'):
        counter = iter(([1], [1, 2]))
        corpus.build_vectors(snapshot(), lambda _: next(counter), 'model', 'rev')
    monkeypatch.setattr(corpus, 'MAX_VECTOR_DOCUMENTS', 1)
    with pytest.raises(ValueError, match='1000'):
        corpus.build_vectors(snapshot(), lambda _: [1], 'model', 'rev')


def test_vector_validation_and_runtime_fallback():
    snap = snapshot()
    vectors = corpus.build_vectors(snap, lambda _: [1, 2], 'model', 'rev')
    opts = dict(encoder=lambda _: [1, 2], vector_index=vectors, model_id='model', revision='rev')
    assert corpus.retrieve(snap, 'alpha', 'semantic', **opts)['results']
    for change in ({'model_id': 'other'}, {'encoder': lambda _: [1]}, {'encoder': lambda _: []}):
        assert 'fallback' in corpus.retrieve(snap, 'alpha', 'hybrid', **{**opts, **change})['status']
    broken = deepcopy(vectors)
    broken['vectors'].pop(next(iter(broken['vectors'])))
    broken['vector_hash'] = corpus._generation(broken['vectors'])
    assert 'document IDs' in corpus.retrieve(snap, 'alpha', 'hybrid', **{**opts, 'vector_index': broken})['status']
    broken = deepcopy(vectors)
    broken['vectors'][next(iter(broken['vectors']))] = [1]
    broken['vector_hash'] = corpus._generation(broken['vectors'])
    assert 'dimension' in corpus.retrieve(snap, 'alpha', 'hybrid', **{**opts, 'vector_index': broken})['status']


def test_evaluation_rejects_invalid_judgments_and_results():
    snap = snapshot()
    query = [dict(id='q', group='test', text='alpha')]
    with pytest.raises(ValueError, match='judgments'):
        corpus.evaluate(snap, query, {'q': {'unknown': 1}}, lambda _: [])
    with pytest.raises(ValueError, match='judgments'):
        corpus.evaluate(snap, query, {'q': {snap['documents'][0]['id']: 0}}, lambda _: [])
    with pytest.raises(ValueError, match='results'):
        corpus.evaluate(snap, query, {}, lambda _: [{'id': 'unknown'}])


def test_vector_limit_and_normalization(monkeypatch):
    monkeypatch.setattr(corpus, '_normalize_url', lambda *args: None)
    with pytest.raises(ValueError, match='Invalid document URL'):
        snapshot()
    monkeypatch.undo()
    snap = snapshot()
    vectors = corpus.build_vectors(snap, lambda _: [1], 'model', 'rev')
    monkeypatch.setattr(corpus, 'MAX_VECTOR_DOCUMENTS', 1)
    with pytest.raises(ValueError, match='1000'):
        corpus._semantic_rank(snap, 'a', lambda _: [1], vectors, 'model', 'rev', 1)


def test_duplicate_normalized_urls_and_query_errors():
    rows = records()
    duplicate = {**rows[0], 'url': rows[0]['url'] + '?utm_source=mail'}
    assert len(corpus.build_snapshot('test', [rows[0], duplicate])['documents']) == 1
    with pytest.raises(ValueError):
        corpus.build_vectors(snapshot(), lambda _: [], 'model', 'rev')


def test_semantic_requires_encoder_and_reports_missing_model():
    with pytest.raises(ValueError, match='unavailable'):
        corpus.retrieve(snapshot(), 'alpha', 'semantic')
    assert 'fallback' in corpus.retrieve(snapshot(), 'alpha', 'hybrid')['status']


def test_missing_vector_options_fall_back():
    result = corpus.retrieve(snapshot(), 'alpha', 'hybrid', encoder=lambda _: [1])
    assert 'fallback' in result['status']
