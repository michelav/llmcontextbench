#!/usr/bin/env python3
"""Prepare a native release preserving benchmark and process-label paths."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from build_dataset import HERE, checked_files, digest, write_json


def build(source: Path, output: Path, version: str, case_list: Path) -> None:
    pin = json.loads((HERE / 'source.json').read_text())
    revision = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    if revision != pin['revision']:
        raise ValueError('Upstream revision differs from source.json')
    if subprocess.check_output(['git', '-C', str(source), 'status', '--porcelain', '--untracked-files=all'], text=True):
        raise ValueError('Upstream must be clean')
    # git inventory ensures a sparse checkout cannot silently narrow the vocabulary.
    tracked = subprocess.check_output(['git', '-C', str(source), 'ls-tree', '-r', '--name-only', 'HEAD', 'benchmark'], text=True)
    metadata_paths = sorted(path for path in tracked.splitlines() if path.endswith('/metadata.json'))
    vocabulary = set()
    metadata_hashes = {}
    for relative in metadata_paths:
        path = source / relative
        vocabulary.add(json.loads(path.read_text())['result']['root_cause'])
        metadata_hashes[relative] = digest(path)
    cases = sorted(set(line.strip() for line in case_list.read_text().splitlines() if line.strip()))
    if not cases:
        raise ValueError('Empty case selection')
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.native-') as temporary:
        root = Path(temporary) / 'release'
        root.mkdir()
        instances = []
        task_instances = []
        for key in cases:
            if f'benchmark/{key}/metadata.json' not in metadata_hashes:
                raise ValueError(f'Unknown case: {key}')
            for directory in ('benchmark', 'process-label'):
                native = source / directory / key
                checked_files(native)
                if directory == 'benchmark' and not (native / 'raw_data').is_dir():
                    raise FileNotFoundError(f'Missing raw_data for {key}')
                if directory == 'process-label' and not (native / 'milestone.json').is_file():
                    raise FileNotFoundError(f'Missing process label for {key}')
                shutil.copytree(native, root / directory / key)
            identifier = 'incident-' + hashlib.sha256(key.encode()).hexdigest()
            instances.append({'instanceId': identifier, 'caseKey': key})
            metadata = json.loads((source / 'benchmark' / key / 'metadata.json').read_text())
            task_instances.append({'instanceId': identifier, 'tasks': [{
                'id': 'diagnose_root_cause', 'parameters': {
                    'query': metadata['query'], 'namespace': metadata['namespace']}}]})
        shutil.copyfile(source / 'LICENSE', root / 'LICENSE.upstream')
        write_json(root / 'tasks.json', {
            'datasetId': pin['datasetId'], 'version': version, 'domain': 'cloud-operations',
            'tasks': [{'id': 'diagnose_root_cause',
                'statement': 'Diagnose the incident in namespace {namespace}: {query}',
                'tags': ['cloud-opsbench', 'rca'], 'contextBlocks': [],
                'validation': {'type': 'cloud-opsbench-scorer'}}]})
        write_json(root / 'tasks.instance.json', {
            'datasetId': pin['datasetId'], 'version': version, 'instances': task_instances})
        write_json(root / 'ctxbench.dataset.json', {'id': pin['datasetId'], 'datasetVersion': version, 'manifestSchemaVersion': 2})
        write_json(root / 'cloudopsbench.manifest.json', {
            'schemaVersion': 2, 'datasetVersion': version, 'upstream': pin,
            'vocabularySource': {'metadataCount': len(metadata_paths), 'fileHashes': metadata_hashes},
            'rootCauseVocabulary': sorted(vocabulary), 'instances': instances})
        write_json(root / 'provenance/build.json', {'builderSha256': digest(Path(__file__)),
                   'sourceKind': 'github-checkout', 'hfReconciliation': 'pending',
                   'files': {p.relative_to(root).as_posix(): digest(p) for p in checked_files(root)}})
        if output.exists():
            existing = {p.relative_to(output).as_posix(): digest(p) for p in checked_files(output)}
            expected = {p.relative_to(root).as_posix(): digest(p) for p in checked_files(root)}
            if existing != expected:
                raise ValueError('Existing release differs; use a new output path')
        else:
            root.rename(output)
    print(json.dumps({'instances': len(instances), 'vocabularySize': len(vocabulary), 'metadataCount': len(metadata_paths)}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--upstream-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--case-list', type=Path, default=HERE / 'pilot-cases.txt')
    args = parser.parse_args()
    build(args.upstream_root.resolve(), args.output, args.version, args.case_list)
