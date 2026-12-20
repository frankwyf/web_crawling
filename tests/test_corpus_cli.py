import json
import sys
from pathlib import Path

import pytest

from web_crawling import cli, corpus_cli

FIXTURES = Path(__file__).parent / 'fixtures' / 'retrieval'


def invoke(monkeypatch, *args):
    monkeypatch.setattr(sys, 'argv', ['web-crawling', *map(str, args)])
    cli.main()


def test_corpus_commands(monkeypatch, tmp_path, capsys):
    corpus = tmp_path / 'corpus.json'
    invoke(monkeypatch, 'corpus-build', '--input', FIXTURES / 'input.json', '--output', corpus)
    assert len(capsys.readouterr().out.strip()) == 64
    invoke(monkeypatch, 'corpus-search', '--corpus', corpus, 'password')
    result = json.loads(capsys.readouterr().out)
    assert result['status'] == 'ok' and result['results'][0]['title'] == 'Password reset'
    invoke(monkeypatch, 'corpus-evaluate', '--corpus', corpus, '--labels', FIXTURES / 'labels.json')
    report = json.loads(capsys.readouterr().out)
    assert report['exact']['top3'] == 1


def test_corpus_cli_fallback_and_vector_build(monkeypatch, tmp_path, capsys):
    corpus = tmp_path / 'corpus.json'
    invoke(monkeypatch, 'corpus-build', '--input', FIXTURES / 'input.json', '--output', corpus)
    capsys.readouterr()

    def unavailable(_):
        raise RuntimeError('unavailable')

    monkeypatch.setattr(corpus_cli, 'LocalEncoder', unavailable)
    options = ['corpus-search', '--corpus', corpus, '--model-dir', tmp_path, '--vectors', tmp_path / 'vectors']
    invoke(monkeypatch, *options, '--mode', 'hybrid', 'password')
    assert 'fallback' in json.loads(capsys.readouterr().out)['status']
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, *options, '--mode', 'semantic', 'password')
    assert exc.value.code == 1
    assert 'unavailable' in capsys.readouterr().err
    with pytest.raises(SystemExit):
        invoke(monkeypatch, 'corpus-search', '--corpus', corpus, '--mode', 'semantic', 'password')
    assert 'require' in capsys.readouterr().err

    class Encoder:
        model_id = 'test'
        revision = 'r1'

        def __init__(self, directory):
            pass

        def __call__(self, text):
            return [1, len(text)]

    monkeypatch.setattr(corpus_cli, 'LocalEncoder', Encoder)
    vectors = tmp_path / 'vectors.json'
    invoke(monkeypatch, 'corpus-vectors', '--corpus', corpus, '--model-dir', tmp_path, '--output', vectors)
    capsys.readouterr()
    invoke(monkeypatch, 'corpus-search', '--corpus', corpus, '--mode', 'hybrid',
           '--model-dir', tmp_path, '--vectors', vectors, 'password')
    assert json.loads(capsys.readouterr().out)['status'] == 'ok'


def test_evaluation_rejects_wrong_generation(monkeypatch, tmp_path, capsys):
    corpus = tmp_path / 'corpus.json'
    invoke(monkeypatch, 'corpus-build', '--input', FIXTURES / 'input.json', '--output', corpus)
    labels = tmp_path / 'labels.json'
    labels.write_text(json.dumps({'generation_id': 'wrong'}))
    with pytest.raises(SystemExit):
        invoke(monkeypatch, 'corpus-evaluate', '--corpus', corpus, '--labels', labels)
    assert 'generation' in capsys.readouterr().err


def test_semantic_evaluation_requires_matching_vectors(monkeypatch, tmp_path, capsys):
    class Encoder:
        model_id = 'test'
        revision = 'r1'

        def __init__(self, directory):
            pass

        def __call__(self, text):
            return [1, len(text)]

    monkeypatch.setattr(corpus_cli, 'LocalEncoder', Encoder)
    corpus, vectors = tmp_path / 'corpus.json', tmp_path / 'vectors.json'
    invoke(monkeypatch, 'corpus-build', '--input', FIXTURES / 'input.json', '--output', corpus)
    invoke(monkeypatch, 'corpus-vectors', '--corpus', corpus, '--model-dir', tmp_path, '--output', vectors)
    capsys.readouterr()
    args = ['corpus-evaluate', '--corpus', corpus, '--labels', FIXTURES / 'labels.json', '--mode', 'hybrid']
    with pytest.raises(SystemExit):
        invoke(monkeypatch, *args)
    assert 'requires' in capsys.readouterr().err
    invoke(monkeypatch, *args, '--model-dir', tmp_path, '--vectors', vectors)
    assert json.loads(capsys.readouterr().out)['exact']['count'] == 12
    vectors.write_text('{}')
    with pytest.raises(SystemExit):
        invoke(monkeypatch, *args, '--model-dir', tmp_path, '--vectors', vectors)
    assert 'fallback' in capsys.readouterr().err
