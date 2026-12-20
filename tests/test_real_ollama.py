"""Opt-in smoke test for an already running, trusted local Ollama service."""
import math
import os

import pytest

from web_crawling.ollama_encoder import OllamaEncoder


@pytest.mark.skipif(not os.environ.get('WEB_CRAWLING_TEST_OLLAMA_MODEL'), reason='No local Ollama model selected')
def test_real_ollama_embedding():
    encoder = OllamaEncoder(os.environ['WEB_CRAWLING_TEST_OLLAMA_MODEL'],
                            os.environ['WEB_CRAWLING_TEST_OLLAMA_DIGEST'],
                            os.environ.get('WEB_CRAWLING_TEST_OLLAMA_URL', 'http://127.0.0.1:11434'))
    vector = encoder('How do I reset a password?')
    assert vector and all(math.isfinite(value) for value in vector) and any(vector)
