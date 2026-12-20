from pathlib import Path

from scripts.check_workflow_pins import check_workflow


def test_workflows_use_immutable_actions():
    paths = list(Path('.github/workflows').glob('*.yml'))
    assert paths
    for path in paths:
        assert not check_workflow(path.read_text(encoding='utf-8'))


def test_mutable_refs_are_rejected():
    assert check_workflow('  - uses: actions/checkout@v4')
    assert not check_workflow('    uses: ./.github/workflows/ci.yml')
