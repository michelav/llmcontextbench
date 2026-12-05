#!/usr/bin/env python3
"""Validate a complete native release offline without model calls."""
import argparse
import hashlib
import json
from pathlib import Path

from build_dataset import checked_files, digest


def check(root: Path) -> dict:
    from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
    from ctxbench.core.fingerprint import tree_digest
    package = CloudOpsBenchDatasetAdapter(root)
    build = json.loads((root / 'provenance/build.json').read_text())
    report = json.loads((root / 'provenance/reconciliation.json').read_text())
    from reconcile_inventory import load_hf
    pin, release, manifest, rows = load_hf(root / 'provenance/huggingface')
    if build['hfReconciliation'] != 'verified' or report['status'] != 'verified':
        raise ValueError('Release reconciliation is unverified')
    if package._manifest['upstream']['revision'] != release['source_commit'] or report['githubRevision'] != release['source_commit']:
        raise ValueError('Release revision mismatch')
    expected_bindings = [{'instanceId': 'incident-' + hashlib.sha256(row['case_key'].encode()).hexdigest(),
                          'caseKey': row['case_key']} for row in sorted(rows, key=lambda row: row['case_key'])]
    if package._manifest['instances'] != expected_bindings:
        raise ValueError('Release incident bindings differ from HF')
    actual_files = {p.relative_to(root).as_posix() for p in checked_files(root)} - {'provenance/build.json'}
    if actual_files != set(build['files']):
        raise ValueError('Release inventory differs from build provenance')
    for name, expected in build['files'].items():
        if digest(root / name) != expected:
            raise ValueError(f'Release file hash mismatch: {name}')
    native_files = {row['path']: row['sha256'] for row in manifest['files']
                    if row['path'].startswith(('benchmark/', 'process-label/'))}
    actual_native = {name for name in actual_files if name.startswith(('benchmark/', 'process-label/'))}
    if actual_native != set(native_files):
        raise ValueError('Release native inventory differs from HF')
    for name, expected in native_files.items():
        if digest(root / name) != expected:
            raise ValueError(f'Release file differs from HF: {name}')
    expected_ids = {'incident-' + hashlib.sha256(row['case_key'].encode()).hexdigest() for row in rows}
    if set(package.list_instance_ids()) != expected_ids or len(expected_ids) != release['case_count']:
        raise ValueError('Release instance coverage differs from HF')
    instructions = package.dataset_instructions()
    for row in rows:
        identifier = 'incident-' + hashlib.sha256(row['case_key'].encode()).hexdigest()
        oracle = package.get_oracle(identifier, 'diagnose_root_cause')
        label = json.loads((root / row['milestone_path']).read_text())['result']
        if oracle != label or oracle != {k: row[k] for k in oracle}:
            raise ValueError(f"Release oracle mismatch: {row['case_key']}")
        payload = package.get_context(identifier, 'diagnose_root_cause', 'json')
        if set(payload.content) - {'raw_data', 'code'} or package.dataset_instructions() != instructions:
            raise ValueError('Invalid public context contract')
    return {'status': 'passed', 'instances': len(rows), 'nativeFiles': len(native_files),
            'treeDigest': tree_digest(root), 'hfRevision': pin['revision']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset-root', type=Path, required=True)
    print(json.dumps(check(parser.parse_args().dataset_root.resolve())))
