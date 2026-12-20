import json
import tarfile
import zipfile
from io import BytesIO

import pytest

from scripts.prepare_release import prepare_release


def test_release_requires_matching_sbom(tmp_path):
    metadata = b'Name: web-crawling-search\nVersion: 0.2.0\n'
    with zipfile.ZipFile(tmp_path / 'test.whl', 'w') as wheel:
        wheel.writestr('test.dist-info/METADATA', metadata)
    with tarfile.open(tmp_path / 'test.tar.gz', 'w:gz') as source:
        info = tarfile.TarInfo('test/PKG-INFO')
        info.size = len(metadata)
        source.addfile(info, BytesIO(metadata))
    with pytest.raises(ValueError, match='SBOM'):
        prepare_release(tmp_path, 'v0.2.0', require_sbom=True)
    sbom = tmp_path / 'sbom-linux-py312.json'
    sbom.write_text(json.dumps({'bomFormat': 'CycloneDX', 'metadata': {
        'component': {'name': 'web-crawling-search', 'version': '0.1.0'}}}))
    with pytest.raises(ValueError, match='match'):
        prepare_release(tmp_path, 'v0.2.0', require_sbom=True)
    sbom.write_text(sbom.read_text().replace('0.1.0', '0.2.0'))
    prepare_release(tmp_path, 'v0.2.0', require_sbom=True)
    assert 'sbom-linux-py312.json' in (tmp_path / 'SHA256SUMS').read_text()
