import pytest

from scripts import benchmark_semantic_scale as scale


def test_scale_benchmark_bounds_and_groups(monkeypatch):
    class Encoder:
        model_id = 'test'
        revision = 'v1'

        def __init__(self, directory):
            pass

        def __call__(self, text):
            return [1, 0]

    monkeypatch.setattr(scale, 'LocalEncoder', Encoder)
    with pytest.raises(ValueError, match='count'):
        scale.benchmark('unused', 1001)
    report = scale.benchmark('unused', 2)
    assert report['documents'] == 2
    assert len(report['groups']) == 3
    assert all(group['count'] == len(scale.TOPICS) for group in report['groups'])
