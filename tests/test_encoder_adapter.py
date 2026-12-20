"""Exercise the optional adapter with local stand-ins, without model downloads."""
import hashlib
import json
import sys
from types import SimpleNamespace as NS

import pytest

from web_crawling.local_encoder import LocalEncoder


class Array:
    def __init__(self, values, ndim=2, shape=(1, 2)):
        self.values, self.ndim, self.shape = values, ndim, shape

    def __getitem__(self, key):
        return self

    def __mul__(self, other):
        return self

    def sum(self, axis):
        self.ndim = 2
        return self

    def clip(self, min):
        return self

    def __truediv__(self, other):
        return self

    def tolist(self):
        return self.values


def setup_model(tmp_path, monkeypatch, external=False):
    hashes = {}
    for filename in ('model.onnx', 'tokenizer.json'):
        (tmp_path / filename).write_bytes(b'fixture')
        hashes[filename] = hashlib.sha256(b'fixture').hexdigest()
    (tmp_path / 'manifest.json').write_text(json.dumps(dict(
        model_id='fake', revision='v1', license='MIT', sha256=hashes,
    )))
    tensor = NS(DESCRIPTOR=NS(full_name='onnx.TensorProto'), data_location=int(external), ListFields=lambda: [])
    model = NS(DESCRIPTOR=NS(full_name='onnx.ModelProto'),
               ListFields=lambda: [(NS(message_type=True, is_repeated=True), [tensor])])
    monkeypatch.setitem(sys.modules, 'onnx', NS(load_model=lambda *a, **kw: model))
    monkeypatch.setitem(sys.modules, 'numpy', NS(int64=int, array=lambda *a, **kw: Array([1, 2])))
    tokenizer = NS(enable_truncation=lambda **kw: None,
                   encode=lambda text: NS(ids=[1], attention_mask=[1], type_ids=[0]))
    monkeypatch.setitem(sys.modules, 'tokenizers', NS(Tokenizer=NS(from_file=lambda path: tokenizer)))
    session = NS(get_inputs=lambda: [NS(name='input_ids')],
                 run=lambda *args: [Array([0.3, 0.7])])
    monkeypatch.setitem(sys.modules, 'onnxruntime', NS(InferenceSession=lambda *a, **kw: session, disable_telemetry_events=lambda: None))
    return session


def test_adapter_runs_and_validates_outputs(tmp_path, monkeypatch):
    session = setup_model(tmp_path, monkeypatch)
    encoder = LocalEncoder(tmp_path)
    assert encoder('hello') == [0.3, 0.7]
    session.run = lambda *args: [Array([0.3, 0.7], ndim=3, shape=(1, 2, 2))]
    assert encoder('hello') == [0.3, 0.7]
    session.run = lambda *args: [Array([], ndim=1)]
    with pytest.raises(ValueError, match='embeddings'):
        encoder('hello')
    session.get_inputs = lambda: [NS(name='unknown')]
    with pytest.raises(ValueError, match='input names'):
        encoder('hello')


def test_external_tensors_are_rejected(tmp_path, monkeypatch):
    setup_model(tmp_path, monkeypatch, external=True)
    with pytest.raises(ValueError, match='External'):
        LocalEncoder(tmp_path)


def test_missing_optional_runtime_is_reported(tmp_path, monkeypatch):
    setup_model(tmp_path, monkeypatch)
    monkeypatch.setitem(sys.modules, 'onnx', None)
    with pytest.raises(RuntimeError, match='optional'):
        LocalEncoder(tmp_path)


def test_incomplete_manifest_is_rejected(tmp_path):
    (tmp_path / 'manifest.json').write_text('{}')
    with pytest.raises(ValueError, match='manifest'):
        LocalEncoder(tmp_path)


def test_invalid_model_length_is_rejected(tmp_path, monkeypatch):
    setup_model(tmp_path, monkeypatch)
    path = tmp_path / 'manifest.json'
    manifest = json.loads(path.read_text())
    manifest['max_length'] = 0
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='max_length'):
        LocalEncoder(tmp_path)
