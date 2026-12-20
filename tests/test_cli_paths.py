import sys

import pytest

from web_crawling import cli


def invoke(monkeypatch, *args):
    monkeypatch.setattr(sys, 'argv', ['web-crawling', *args])
    cli.main()


@pytest.mark.parametrize('command', ['load', 'print word', 'find some words', 'web'])
def test_cli_dispatch(monkeypatch, tmp_path, command):
    calls = []
    monkeypatch.setattr(cli, 'handle_command', lambda *a, **kw: calls.append((a, kw)))
    monkeypatch.setattr(cli, 'run_web_ui', lambda *a, **kw: calls.append((a, kw)))
    parts = command.split()
    # Options precede positional arguments for the find command.
    invoke(monkeypatch, parts[0], '--index-file', str(tmp_path / 'index.json'), *parts[1:])
    assert len(calls) == 1


def test_web_access_log_dispatch(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(cli, 'run_web_ui', lambda *a, **kw: calls.append(kw))
    invoke(monkeypatch, 'web', '--access-log', str(tmp_path / 'access.log'))
    assert calls == [{'log_file_path': str(tmp_path / 'access.log')}]


def test_interactive_loop_and_commands(monkeypatch):
    commands = iter(['invalid', 'exit'])
    monkeypatch.setattr('builtins.input', lambda _: next(commands))
    monkeypatch.setattr(cli, 'ensure_index_loaded', lambda _: None)
    invoke(monkeypatch, 'interactive')
    cli.handle_command('print', 'index', 'base', 0)
    cli.handle_command('find', 'index', 'base', 0)
    cli.handle_command('exit', 'index', 'base', 0)


def test_build_with_snapshot(monkeypatch, tmp_path):
    calls = []

    def crawl(*args, document_sink, **kwargs):
        document_sink(dict(url='https://example.test/a', title='Title', text='Body',
                           fetched_at='2026-12-01T00:00:00Z'))
        return [['body']], ['https://example.test/a'], [0]

    monkeypatch.setattr(cli, 'crawl_website_by_mode', crawl)
    monkeypatch.setattr(cli, 'build_index', lambda *args: {})
    monkeypatch.setattr(cli, 'generate_crawl_report', lambda *args: calls.append(args))
    monkeypatch.setattr(cli, 'get_last_crawl_stats', lambda: None)
    invoke(monkeypatch, 'build', '--index-file', str(tmp_path / 'index.json'),
           '--report-file', str(tmp_path / 'report.json'), '--corpus-file', str(tmp_path / 'corpus.json'),
           '--dataset-id', 'test')
    assert (tmp_path / 'corpus.json').exists() and calls


def test_build_requires_dataset_and_distinct_paths(monkeypatch, tmp_path):
    with pytest.raises(SystemExit):
        invoke(monkeypatch, 'build', '--corpus-file', str(tmp_path / 'corpus'))
    with pytest.raises(SystemExit):
        invoke(monkeypatch, 'build', '--index-file', str(tmp_path / 'same'),
               '--corpus-file', str(tmp_path / 'same'), '--dataset-id', 'test')


def test_legacy_commands_and_benchmark_summaries(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, 'ensure_index_loaded', lambda _: None)
    monkeypatch.setattr(cli, 'print_index', lambda word, index: print('printed', word))
    monkeypatch.setattr(cli, 'find_pages', lambda query, index: print('found', query))
    cli.handle_command('print word', 'unused', 'base', 0)
    cli.handle_command('find word', 'unused', 'base', 0)
    monkeypatch.setattr(cli, 'run_benchmark_suite', lambda **kw: {
        'metrics': {'operations': 1}, 'regression_detected': True,
    })
    cli.handle_command('benchmark', 'unused', 'base', 0, report_file=str(tmp_path / 'history'))
    invoke(monkeypatch, 'benchmark')
    output = capsys.readouterr().out
    assert 'printed word' in output and 'found word' in output and 'Regression: detected' in output


def test_cli_prints_success_and_failure_for_build(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, 'crawl_website_by_mode', lambda *a, **kw: ([['word']], ['https://example.test'], [0]))
    monkeypatch.setattr(cli, 'build_index', lambda *a: {})
    monkeypatch.setattr(cli, 'generate_crawl_report', lambda *a: None)
    monkeypatch.setattr(cli, 'get_last_crawl_stats', lambda: None)
    cli.handle_command('build', tmp_path / 'missing', 'base', 0, report_file=tmp_path / 'report')
    assert 'Failed to build' in capsys.readouterr().out


def test_cli_print_empty_benchmark_and_existing_index(monkeypatch, tmp_path, capsys):
    cli._print_benchmark_summary({})
    assert 'Regression: none' in capsys.readouterr().out
    target = tmp_path / 'index.json'
    target.write_text('{}')
    monkeypatch.setattr(cli, 'crawl_website_by_mode', lambda *a, **kw: ([['a']], ['url'], [0]))
    monkeypatch.setattr(cli, 'build_index', lambda *a: {})
    monkeypatch.setattr(cli, 'generate_crawl_report', lambda *a: None)
    monkeypatch.setattr(cli, 'get_last_crawl_stats', lambda: None)
    cli.handle_command('build', target, 'base', 0, report_file=tmp_path / 'report')
    assert 'built and saved' in capsys.readouterr().out
