import json
from copy import deepcopy
from pathlib import Path

import pytest

from web_crawling.corpus import (
    build_snapshot,
    build_vectors,
    evaluate,
    load_snapshot,
    retrieve,
    save_snapshot,
    validate_snapshot,
)

FIXTURE = Path(__file__).parent / 'fixtures' / 'retrieval'


def records():
    return [
        dict(url='https://example.test/a', title='Password', text='Reset a secret.', fetched_at='2026-12-01T00:00:00Z'),
        dict(url='https://example.test/b', title='Backup', text='Restore a database.', fetched_at='2026-12-01T00:00:00Z'),
    ]


def test_snapshot_is_deterministic_atomic_and_rejects_tampering(tmp_path):
    rows = records()
    snapshot = build_snapshot('test', rows + rows[:1])
    assert snapshot == build_snapshot('test', reversed(rows))
    path = tmp_path / 'snapshot.json'
    save_snapshot(path, snapshot)
    assert load_snapshot(path) == snapshot
    changed = deepcopy(snapshot)
    changed['documents'][0]['text'] = 'modified'
    with pytest.raises(ValueError):
        save_snapshot(path, changed)
    assert load_snapshot(path) == snapshot
    assert build_snapshot('test', rows[:1])['generation_id'] != snapshot['generation_id']


@pytest.mark.parametrize('url', ['file:///tmp/a', 'https://user@example.test/a', 'https://example.test:bad/a',
                                 'https://example.test/a#fragment'])
def test_snapshot_rejects_unsafe_sources(url):
    row = records()[0]
    row['url'] = url
    with pytest.raises(ValueError):
        build_snapshot('test', [row])


def test_vector_retrieval_and_fallback_do_not_mix_generations():
    snapshot = build_snapshot('test', records())

    def encoder(text):
        return [1, 0] if any(word in text.lower() for word in ('password', 'secret')) else [0, 1]

    vectors = build_vectors(snapshot, encoder, 'fake', 'v1')
    options = dict(encoder=encoder, vector_index=vectors, model_id='fake', revision='v1')
    for mode in ('keyword', 'semantic', 'hybrid'):
        result = retrieve(snapshot, 'password', mode, **options)
        assert result['results'][0]['url'].endswith('/a')
        assert result['results'][0]['snippet'] == 'Reset a secret.'
    broken = deepcopy(vectors)
    broken['generation_id'] = 'wrong'
    options['vector_index'] = broken
    assert 'fallback' in retrieve(snapshot, 'password', 'hybrid', **options)['status']
    with pytest.raises(ValueError, match='unavailable'):
        retrieve(snapshot, 'password', 'semantic', **options)
    broken = deepcopy(vectors)
    broken['vectors'][next(iter(broken['vectors']))] = [9, 9]
    options['vector_index'] = broken
    assert 'integrity' in retrieve(snapshot, 'password', 'hybrid', **options)['status']
    with pytest.raises(ValueError):
        build_vectors(snapshot, lambda _: [float('nan')], 'fake', 'v1')


def test_frozen_labels_and_baseline():
    data = json.loads((FIXTURE / 'input.json').read_text(encoding='utf-8'))
    labels = json.loads((FIXTURE / 'labels.json').read_text(encoding='utf-8'))
    snapshot = validate_snapshot(build_snapshot(data['dataset_id'], data['documents']))
    assert snapshot['generation_id'] == labels['generation_id']
    assert len(labels['queries']) >= 40
    report = evaluate(snapshot, labels['queries'], labels['qrels'],
                      lambda query: retrieve(snapshot, query)['results'])
    assert report['exact']['count'] == 12
    assert report['exact']['top3'] == 1
    assert report['no_answer']['no_answer_hit'] == 0


def test_optional_similarity_filter():
    from web_crawling.corpus import build_snapshot, build_vectors, retrieve

    docs = [dict(url='https://example.test/a', title='Alpha', text='alpha', fetched_at='2026-01-01T00:00:00Z'),
            dict(url='https://example.test/b', title='Beta', text='beta', fetched_at='2026-01-01T00:00:00Z')]
    snapshot = build_snapshot('test', docs)
    def encoder(text):
        return [1, 0] if 'alpha' in text.lower() else [0, 1]
    vectors = build_vectors(snapshot, encoder, 'test', 'v1')
    options = dict(encoder=encoder, vector_index=vectors, model_id='test', revision='v1')
    assert len(retrieve(snapshot, 'alpha', 'semantic', **options)['results']) == 2
    assert len(retrieve(snapshot, 'alpha', 'semantic', min_similarity=0.5, **options)['results']) == 1
    assert not retrieve(snapshot, 'alpha', 'semantic', min_similarity=1,
                        **dict(options, encoder=lambda text: [1, 1]))['results']
    with pytest.raises(ValueError, match='Minimum similarity'):
        retrieve(snapshot, 'alpha', 'semantic', min_similarity=float('nan'), **options)
