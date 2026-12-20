"""Opt-in smoke test for a user-supplied, locally verified ONNX model."""
import math
import os

import pytest

from web_crawling.local_encoder import LocalEncoder


@pytest.mark.skipif(not os.environ.get('WEB_CRAWLING_TEST_MODEL'), reason='No local model explicitly selected')
def test_real_encoder_runs_offline():
    encoder = LocalEncoder(os.environ['WEB_CRAWLING_TEST_MODEL'])
    vectors = [encoder(text) for text in ('Reset a forgotten password', '重置忘记的密码')]
    assert len(vectors[0]) == len(vectors[1]) > 0
    assert all(math.isfinite(value) for vector in vectors for value in vector)
    assert all(any(vector) for vector in vectors)
