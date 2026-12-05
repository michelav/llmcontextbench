#!/usr/bin/env python3
"""Reconcile a pinned HF index and native GitHub checkout offline."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess

from build_dataset import HERE, checked_files, digest, write_json


FAMILIES = ('benchmark', 'process-label', 'golden-trajectory')


def load_hf(root: Path) -> tuple[dict, dict, dict, list[dict]]:
    pin = json.loads((HERE / 'hf-source.json').read_text())
    for name, expected in pin['files'].items():
        if digest(root / name) != expected:
            raise ValueError(f'HF administrative hash mismatch: {name}')
    release = json.loads((root / 'release.json').read_text())
    manifest = json.loads((root / 'manifest.json').read_text())
    rows = [json.loads(line) for line in (root / 'index.jsonl').read_text().splitlines() if line.strip()]
    if release['distribution_version'] != pin['distributionVersion']:
        raise ValueError('HF distribution version mismatch')
    return pin, release, manifest, rows


def reconcile(source: Path, hf_root: Path) -> tuple[dict, list[str]]:
    pin, release, manifest, rows = load_hf(hf_root)
    github = json.loads((HERE / 'source.json').read_text())
    revision = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip()
    if revision != github['revision'] or release['source_commit'] != revision or manifest['source_commit'] != revision:
        raise ValueError('HF and GitHub revision mismatch')
    if subprocess.check_output(['git', '-C', str(source), 'status', '--porcelain', '--untracked-files=all'], text=True):
        raise ValueError('Upstream must be clean')
    for family in FAMILIES:
        tree = subprocess.check_output(['git', '-C', str(source), 'rev-parse', f'HEAD:{family}'], text=True).strip()
        if tree != release['source_tree_ids'][family]:
            raise ValueError(f'HF and GitHub tree mismatch: {family}')
    tracked = set(subprocess.check_output([
        'git', '-C', str(source), 'ls-tree', '-r', '--name-only', 'HEAD', *FAMILIES], text=True).splitlines())
    files = {row['path']: row for row in manifest['files']}
    if len(files) != len(manifest['files']):
        raise ValueError('Duplicate manifest file path')
    hf_paths = {p for p in files if p.startswith(tuple(f + '/' for f in FAMILIES))}
    if tracked != hf_paths:
        raise ValueError('HF and GitHub file inventories differ')
    keys = [row['case_key'] for row in rows]
    metadata_keys = {p[len('benchmark/'):-len('/metadata.json')] for p in tracked if p.startswith('benchmark/') and p.endswith('/metadata.json')}
    if len(keys) != len(set(keys)) or set(keys) != metadata_keys:
        raise ValueError('Duplicate or inconsistent incident inventory')
    systems = dict(sorted(Counter(row['system'] for row in rows).items()))
    categories = dict(sorted(Counter(row['system'] + '/' + row['category'] for row in rows).items()))
    if len(rows) != release['case_count'] or systems != release['cases_by_system'] or categories != release['cases_by_system_category']:
        raise ValueError('HF release counts differ from index')
    # The release scope matches the existing native builder. Golden paths remain indexed.
    native_paths = {p for p in tracked if p.startswith(('benchmark/', 'process-label/'))}
    materialized = {p.relative_to(source).as_posix() for family in ('benchmark', 'process-label') for p in checked_files(source / family)}
    if materialized != native_paths:
        raise ValueError('Native checkout is incomplete or contains unexpected files')
    for relative in sorted(native_paths):
        path = source / relative
        expected = files[relative]
        if path.stat().st_size != expected['size_bytes'] or digest(path) != expected['sha256']:
            raise ValueError(f'Native file differs from HF: {relative}')
    for row in rows:
        key = row['case_key']
        parts = key.split('/')
        if len(parts) != 3 or any(p in {'', '.', '..'} for p in parts):
            raise ValueError(f'Invalid case key: {key}')
        metadata_path = f'benchmark/{key}/metadata.json'
        milestone_path = f'process-label/{key}/milestone.json'
        metadata = json.loads((source / metadata_path).read_text())
        label = json.loads((source / milestone_path).read_text())
        expected = {'case_id': parts[2], 'system': parts[0], 'category': parts[1],
                    'metadata_path': metadata_path, 'milestone_path': milestone_path,
                    'tool_cache_path': f'benchmark/{key}/tool_cache.json',
                    **{k: metadata[k] for k in ('namespace', 'query', 'difficulty')},
                    **metadata['result']}
        if any(row[k] != value for k, value in expected.items()):
            raise ValueError(f'Index fields differ from metadata: {key}')
        if label['result'] != metadata['result']:
            raise ValueError(f'Oracle differs from process label: {key}')
        trajectories = sorted(p for p in tracked if p.startswith(f'golden-trajectory/{key}/'))
        if sorted(row['trajectory_paths']) != trajectories or row['tool_cache_path'] not in tracked:
            raise ValueError(f'Invalid native references: {key}')
    if digest(source / 'LICENSE') != files['LICENSE']['sha256']:
        raise ValueError('Upstream license differs from HF')
    return {'schemaVersion': 1, 'status': 'verified', 'githubRevision': revision,
            'huggingFace': pin, 'caseCount': len(rows), 'casesBySystem': systems,
            'casesBySystemCategory': categories, 'nativeFileCount': len(native_paths),
            'nativeBytes': sum(files[p]['size_bytes'] for p in native_paths),
            'vocabularySize': len({row['root_cause'] for row in rows}),
            'trajectoryContentVerification': 'not-performed', 'divergences': []}, sorted(keys)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--upstream-root', type=Path, required=True)
    parser.add_argument('--hf-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report, cases = reconcile(args.upstream_root.resolve(), args.hf_root.resolve())
    args.output.mkdir(parents=True, exist_ok=True)
    write_json(args.output / 'reconciliation.json', report)
    (args.output / 'cases.txt').write_text('\n'.join(cases) + '\n')
    print(json.dumps(report))
