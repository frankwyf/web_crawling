"""Check local workflows for immutable third-party action references."""
import re
from pathlib import Path

PIN = re.compile(r'^[\w.-]+/[\w./-]+@[0-9a-f]{40}$')


def check_workflow(text):
    errors = []
    for number, line in enumerate(text.splitlines(), 1):
        match = re.match(r'\s*(?:-\s*)?uses:\s*([^\s#]+)', line)
        if match:
            ref = match.group(1)
            if not ref.startswith('./') and not PIN.fullmatch(ref):
                errors.append(f'{number}: {ref}')
    return errors


if __name__ == '__main__':
    failures = []
    for path in sorted(Path('.github/workflows').glob('*.yml')):
        failures.extend(f'{path}:{error}' for error in check_workflow(path.read_text(encoding='utf-8')))
    if failures:
        raise SystemExit('\n'.join(failures))
    print('Workflow action references are pinned.')
