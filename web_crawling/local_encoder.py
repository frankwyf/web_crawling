"""Optional local ONNX encoder for exported mean-pooling sentence models."""
import hashlib
import json
from pathlib import Path


class LocalEncoder:
    """Load only explicitly supplied, hash-verified local files. No downloads."""

    def __init__(self, directory):
        root = Path(directory).resolve()
        manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
        if not manifest.get('model_id') or not manifest.get('revision') or not manifest.get('license'):
            raise ValueError('Model manifest requires model_id, revision and license')
        for filename in ('model.onnx', 'tokenizer.json'):
            path = root / filename
            if path.is_symlink() or not path.is_file():
                raise ValueError(f'Missing or linked model file: {filename}')
            hasher = hashlib.sha256()
            with path.open('rb') as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                    hasher.update(chunk)
            if hasher.hexdigest() != manifest.get('sha256', {}).get(filename):
                raise ValueError(f'Model file hash mismatch: {filename}')
        try:
            import numpy as np
            import onnx
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError as error:
            raise RuntimeError('Local semantic search requires the optional semantic dependencies') from error
        model = onnx.load_model(str(root / 'model.onnx'), load_external_data=False)

        def check_embedded(message):
            if message.DESCRIPTOR.full_name == 'onnx.TensorProto' and message.data_location != 0:
                raise ValueError('External ONNX tensor data is not supported')
            for field, value in message.ListFields():
                if field.message_type is not None:
                    for child in value if field.is_repeated else (value,):
                        check_embedded(child)

        check_embedded(model)
        ort.disable_telemetry_events()
        self.np = np
        self.tokenizer = Tokenizer.from_file(str(root / 'tokenizer.json'))
        max_length = manifest.get('max_length', 256)
        if type(max_length) is not int or not 1 <= max_length <= 8192:
            raise ValueError('Model max_length must be an integer between 1 and 8192')
        self.tokenizer.enable_truncation(max_length=max_length)
        self.session = ort.InferenceSession(str(root / 'model.onnx'), providers=['CPUExecutionProvider'])
        self.model_id = manifest['model_id']
        self.revision = manifest['revision']

    def __call__(self, text):
        encoded = self.tokenizer.encode(text)
        np = self.np
        values = {'input_ids': np.array([encoded.ids], dtype=np.int64),
                  'attention_mask': np.array([encoded.attention_mask], dtype=np.int64),
                  'token_type_ids': np.array([encoded.type_ids], dtype=np.int64)}
        names = [item.name for item in self.session.get_inputs()]
        if not set(names) <= set(values):
            raise ValueError('Model uses unsupported input names')
        inputs = {name: values[name] for name in names}
        output = self.session.run(None, inputs)[0]
        if output.ndim == 3:
            mask = values['attention_mask'][..., None]
            output = (output * mask).sum(axis=1) / mask.sum(axis=1).clip(min=1)
        if output.ndim != 2 or output.shape[0] != 1:
            raise ValueError('Expected sentence or token embeddings')
        return output[0].tolist()
