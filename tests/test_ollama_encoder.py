import io
import json
from urllib.error import URLError

import pytest

from web_crawling import corpus_cli, ollama_encoder

DIGEST = 'a' * 64
MODEL = 'local-embed:latest'


class FakeOpener:
    def __init__(self):
        self.digest = DIGEST
        self.info = {'capabilities': ['embedding']}
        self.embedding = {'embeddings': [[0.25, 0.75]]}
        self.requests = []

    def open(self, request, timeout):
        path = request.full_url.split(':11434')[-1]
        data = json.loads(request.data) if request.data else None
        self.requests.append((path, data))
        if path == '/api/tags':
            result = {'models': [{'name': MODEL, 'digest': self.digest}]}
        elif path == '/api/show':
            result = self.info
        else:
            result = self.embedding
        return io.BytesIO(json.dumps(result).encode())


@pytest.fixture
def fake(monkeypatch):
    opener = FakeOpener()
    monkeypatch.setattr(ollama_encoder, 'build_opener', lambda *args: opener)
    return opener


def test_pinned_local_embedding(fake):
    encoder = ollama_encoder.OllamaEncoder(MODEL, 'sha256:' + DIGEST)
    assert encoder.model_id == 'ollama:' + MODEL
    assert encoder.revision == 'sha256:' + DIGEST
    assert encoder('hello') == [0.25, 0.75]
    assert ('/api/embed', {'model': MODEL, 'input': 'hello', 'truncate': False}) in fake.requests
    fake.digest = 'b' * 64
    with pytest.raises(ValueError, match='digest'):
        encoder('hello')


@pytest.mark.parametrize('url', [
    'https://127.0.0.1:11434', 'http://example.com', 'http://192.168.1.1',
    'http://user@127.0.0.1', 'http://127.0.0.1/path', 'http://127.0.0.1?x=1',
    'http://127.0.0.1:0', 'http://127.0.0.1:bad',
])
def test_reject_non_loopback_or_non_origin(fake, url):
    with pytest.raises(ValueError, match='Ollama URL'):
        ollama_encoder.OllamaEncoder(MODEL, DIGEST, url)
    assert not fake.requests


def test_reject_unpinned_missing_and_remote_models(fake):
    with pytest.raises(ValueError, match='model name'):
        ollama_encoder.OllamaEncoder('', DIGEST)
    with pytest.raises(ValueError, match='SHA-256'):
        ollama_encoder.OllamaEncoder(MODEL, 'short')
    with pytest.raises(ValueError, match='digest'):
        ollama_encoder.OllamaEncoder(MODEL, 'b' * 64)
    fake.info = {'capabilities': ['completion']}
    with pytest.raises(ValueError, match='embedding capability'):
        ollama_encoder.OllamaEncoder(MODEL, DIGEST)
    fake.info = {'capabilities': ['embedding'], 'remote_host': 'https://example.com'}
    with pytest.raises(ValueError, match='Remote'):
        ollama_encoder.OllamaEncoder(MODEL, DIGEST)


def test_invalid_responses_and_network_error(fake, monkeypatch):
    encoder = ollama_encoder.OllamaEncoder(MODEL, DIGEST)
    fake.embedding = {'embeddings': []}
    with pytest.raises(ValueError, match='embeddings'):
        encoder('hello')
    monkeypatch.setattr(fake, 'open', lambda *a, **kw: io.BytesIO(b'[]'))
    with pytest.raises(ValueError, match='Invalid Ollama response'):
        encoder('hello')
    monkeypatch.setattr(ollama_encoder, 'MAX_RESPONSE_BYTES', 1)
    with pytest.raises(ValueError, match='size limit'):
        encoder('hello')
    def unavailable(*args, **kwargs):
        raise URLError('offline')
    monkeypatch.setattr(fake, 'open', unavailable)
    with pytest.raises(RuntimeError, match='Local Ollama'):
        encoder('hello')


def test_redirect_and_cli_options(fake):
    with pytest.raises(ValueError, match='redirects'):
        ollama_encoder.NoRedirect().redirect_request(None, None, 302, '', {}, 'http://example.com')
    from types import SimpleNamespace
    args = SimpleNamespace(ollama_model=MODEL, ollama_digest=DIGEST, ollama_url='http://127.0.0.1:11434',
                           model_dir=None)
    assert isinstance(corpus_cli.make_encoder(args), ollama_encoder.OllamaEncoder)
    args.ollama_model = None
    with pytest.raises(ValueError, match='requires'):
        corpus_cli.make_encoder(args)
    args.ollama_digest = None
    with pytest.raises(ValueError, match='Specify'):
        corpus_cli.make_encoder(args)
