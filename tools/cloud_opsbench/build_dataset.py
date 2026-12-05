#!/usr/bin/env python3
"""Build an offline, provenance-pinned Cloud-OpsBench raw snapshot package."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def checked_files(root: Path) -> list[Path]:
    files = []
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            raise ValueError(f'Symlink is not supported: {path}')
        if path.is_file():
            files.append(path)
    return files


def build(args: argparse.Namespace) -> None:
    pin = json.loads((HERE / 'source.json').read_text())
    source = args.upstream_root.resolve()
    revision = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    if revision != pin['revision']:
        raise ValueError(f"Expected upstream revision {pin['revision']}, found {revision}")
    dirty = subprocess.check_output(['git', '-C', str(source), 'status', '--porcelain', '--untracked-files=all'], text=True)
    if dirty:
        raise ValueError('Upstream checkout must be clean')
    cases = sorted(set(line.strip() for line in args.case_list.read_text().splitlines() if line.strip()))
    if not cases:
        raise ValueError('Case list is empty')
    destination = args.output.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.cloud-opsbench-', dir=destination.parent) as temporary:
        root = Path(temporary) / 'release'
        root.mkdir()
        instances, provenance = [], []
        for key in cases:
            parts = key.split('/')
            if len(parts) != 3 or parts[0] not in {'boutique', 'trainticket'} or any(p in {'', '.', '..'} for p in parts):
                raise ValueError(f'Invalid case key: {key}')
            instance = 'incident-' + hashlib.sha256(key.encode()).hexdigest()
            case = source / 'benchmark' / key
            metadata = json.loads((case / 'metadata.json').read_text())
            annotation = source / 'process-label' / key / 'milestone.json'
            json.loads(annotation.read_text())
            for required in ('raw_data', 'tool_cache.json'):
                if not (case / required).exists():
                    raise ValueError(f'Missing {key}/{required}')
            checked_files(case)
            shutil.copytree(case, root / 'snapshots' / instance)
            blocks, inventory = [], []
            for family in ('raw_data', 'code'):
                directory = case / family
                for index, path in enumerate(checked_files(directory)):
                    public_path = path.relative_to(case).as_posix()
                    content = path.read_bytes().decode('utf-8')
                    blocks.append({'id': f'{family}-{index:05d}', 'type': 'text',
                                   'content': f'FILE {public_path}\n{content}'})
                    inventory.append({'path': public_path, 'bytes': path.stat().st_size, 'sha256': digest(path)})
            write_json(root / 'context' / instance / 'blocks.json', {'evidence': blocks})
            write_json(root / 'evaluation' / instance / 'oracle.json', metadata['result'])
            shutil.copyfile(annotation, root / 'evaluation' / instance / 'milestone.json')
            instances.append({'instanceId': instance, 'contextBlocks': f'context/{instance}/blocks.json',
                              'tasks': [{'id': 'diagnose_root_cause', 'parameters': {
                                  'query': metadata['query'], 'namespace': metadata['namespace']}}]})
            provenance.append({'instanceId': instance, 'caseKey': key, 'system': parts[0],
                               'publicFiles': inventory, 'toolCacheBytes': (case / 'tool_cache.json').stat().st_size})
        write_json(root / 'ctxbench.dataset.json', {'id': pin['datasetId'], 'datasetVersion': args.version, 'manifestSchemaVersion': 1})
        write_json(root / 'tasks.json', {'datasetId': pin['datasetId'], 'version': args.version,
                   'tasks': [{'id': 'diagnose_root_cause', 'statement': 'Diagnose the incident in namespace {namespace}: {query}',
                              'tags': ['cloud-opsbench', 'rca'], 'validation': {'type': 'cloud-opsbench-scorer'},
                              'contextBlocks': []}]})
        write_json(root / 'tasks.instance.json', {'datasetId': pin['datasetId'], 'version': args.version, 'instances': instances})
        (root / 'dataset-instructions.txt').write_text(
            'Return a JSON object with top_3_predictions, ordered by confidence. Each prediction must include fault_object and root_cause.\n')
        shutil.copyfile(source / 'LICENSE', root / 'LICENSE.upstream')
        write_json(root / 'provenance' / 'instances.json', provenance)
        files = {p.relative_to(root).as_posix(): digest(p) for p in checked_files(root)}
        write_json(root / 'provenance' / 'build.json', {**pin, 'version': args.version,
                   'sourceKind': 'github-checkout', 'selection': cases, 'projection': 'raw-files-v1',
                   'builderSha256': digest(Path(__file__)), 'files': files,
                   'pending': ['CLI adapter discovery', 'tool case binding', 'scorer registration', 'cache-only evidence audit']})
        if destination.exists():
            existing = {p.relative_to(destination).as_posix(): digest(p) for p in checked_files(destination)}
            expected = {p.relative_to(root).as_posix(): digest(p) for p in checked_files(root)}
            if existing != expected:
                raise ValueError('Destination exists with different content; choose a new release path')
        else:
            root.rename(destination)
    print(json.dumps({'output': str(destination), 'instances': len(instances), 'revision': revision}))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--upstream-root', type=Path, required=True)
    parser.add_argument('--case-list', type=Path, default=HERE / 'pilot-cases.txt')
    parser.add_argument('--version', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build(args)


if __name__ == '__main__':
    main()
