"""Generate a scoped CycloneDX inventory from an installed wheel environment."""
import argparse
import importlib.metadata as metadata
import json
import platform
from collections import deque
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


def inventory(root='web-crawling-search'):
    pending = deque([(root, frozenset())])
    visited = set()
    components = {}
    dependencies = {}
    while pending:
        name, extras = pending.popleft()
        name = canonicalize_name(name)
        key = (name, extras)
        if key in visited:
            continue
        visited.add(key)
        dist = metadata.distribution(name)
        ref = f'pkg:pypi/{name}@{dist.version}'
        components[name] = dict(type='application' if name == canonicalize_name(root) else 'library',
                                name=name, version=dist.version, purl=ref, **{'bom-ref': ref})
        children = dependencies.setdefault(ref, set())
        for raw in dist.requires or []:
            requirement = Requirement(raw)
            if requirement.marker and not any(requirement.marker.evaluate({'extra': extra})
                                              for extra in ('', *extras)):
                continue
            child = metadata.distribution(requirement.name)
            if requirement.specifier and child.version not in requirement.specifier:
                raise ValueError(f'Installed dependency does not satisfy {requirement}')
            child_name = canonicalize_name(requirement.name)
            children.add(f'pkg:pypi/{child_name}@{child.version}')
            pending.append((child_name, frozenset(requirement.extras)))
    root_component = components.pop(canonicalize_name(root))
    return {
        'bomFormat': 'CycloneDX', 'specVersion': '1.5', 'version': 1,
        'metadata': {'component': root_component, 'properties': [
            {'name': 'web-crawling:scope', 'value': 'installed default runtime dependencies'},
            {'name': 'web-crawling:platform', 'value': platform.platform()},
            {'name': 'web-crawling:python', 'value': platform.python_version()},
        ]},
        'components': [components[name] for name in sorted(components)],
        'dependencies': [{'ref': ref, 'dependsOn': sorted(children)}
                         for ref, children in sorted(dependencies.items())],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(inventory(), indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
