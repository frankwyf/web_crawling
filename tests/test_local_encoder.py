import hashlib
import json

import pytest

from web_crawling.local_encoder import LocalEncoder


def test_local_model_requires_verified_files(tmp_path):
    manifest = dict(model_id='fixture', revision='r1', license='MIT', sha256={})
    (tmp_path / 'manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='Missing'):
        LocalEncoder(tmp_path)
    for filename in ('model.onnx', 'tokenizer.json'):
        (tmp_path / filename).write_bytes(b'fixture')
    with pytest.raises(ValueError, match='hash mismatch'):
        LocalEncoder(tmp_path)
    assert hashlib.sha256(b'fixture').hexdigest()
