"""Opt-in embeddings from a trusted loopback Ollama server. Never pulls models."""
import ipaddress
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

MAX_RESPONSE_BYTES = 8 * 1024 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Ollama redirects are not permitted')


class OllamaEncoder:
    def __init__(self, model, digest, url='http://127.0.0.1:11434'):
        parts = urlsplit(url)
        try:
            address = ipaddress.ip_address(parts.hostname or '')
            port = parts.port
        except ValueError as error:
            raise ValueError('Ollama URL must use a literal loopback IP and valid port') from error
        if (parts.scheme != 'http' or not address.is_loopback or parts.username is not None
                or parts.password is not None or parts.path not in ('', '/') or parts.query or parts.fragment
                or port == 0):
            raise ValueError('Ollama URL must be a plain HTTP loopback origin')
        if not isinstance(model, str) or not model.strip() or len(model) > 256:
            raise ValueError('An explicit Ollama model name is required')
        digest = digest.removeprefix('sha256:') if isinstance(digest, str) else ''
        if not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('A full lowercase SHA-256 Ollama model digest is required')
        self.base = url.rstrip('/')
        self.model = model
        self.digest = digest
        self.model_id = f'ollama:{model}'
        self.revision = f'sha256:{digest}'
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self._check_digest()
        info = self._request('/api/show', {'model': model})
        if info.get('remote_model') or info.get('remote_host'):
            raise ValueError('Remote Ollama models are not permitted')
        if 'embedding' not in info.get('capabilities', []):
            raise ValueError('Selected Ollama model does not declare embedding capability')

    def _request(self, path, data=None):
        request = Request(self.base + path, data=json.dumps(data).encode() if data is not None else None,
                          headers={'Content-Type': 'application/json'})
        try:
            with self.opener.open(request, timeout=60) as response:
                body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ValueError('Ollama response exceeds size limit')
            result = json.loads(body)
            if not isinstance(result, dict):
                raise ValueError('Invalid Ollama response')
            return result
        except (HTTPError, URLError, OSError, UnicodeError, json.JSONDecodeError) as error:
            raise RuntimeError(f'Local Ollama request failed: {error}') from error

    def _check_digest(self):
        models = self._request('/api/tags').get('models', [])
        if not any(item.get('name') == self.model and item.get('digest', '').removeprefix('sha256:') == self.digest
                   for item in models):
            raise ValueError('Ollama model is missing or its digest does not match')

    def __call__(self, text):
        self._check_digest()
        result = self._request('/api/embed', {'model': self.model, 'input': text, 'truncate': False})
        self._check_digest()
        vectors = result.get('embeddings')
        if not isinstance(vectors, list) or len(vectors) != 1 or not isinstance(vectors[0], list):
            raise ValueError('Ollama returned invalid embeddings')
        return vectors[0]
