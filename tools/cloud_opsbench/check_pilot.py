#!/usr/bin/env python3
"""Verify pilot content integrity, determinism, package loading and native scoring."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from build_dataset import digest


def check(root: Path, upstream: Path) -> None:
    manifest = json.loads((root / 'provenance/build.json').read_text())
    for name, expected in manifest['files'].items():
        assert digest(root / name) == expected, name
    bindings = json.loads((root / 'tasks.instance.json').read_text())['instances']
    provenance = json.loads((root / 'provenance/instances.json').read_text())
    assert {item['system'] for item in provenance} == {'boutique', 'trainticket'}
    assert len(bindings) == len(provenance) == 2
    sys.path.insert(0, str(upstream / 'agents/cloudops_agent'))
    spec = importlib.util.spec_from_file_location('native_cloudops_evaluation', upstream / 'agents/cloudops_agent/evaluation.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for item in provenance:
        identifier = item['instanceId']
        blocks = json.loads((root / 'context' / identifier / 'blocks.json').read_text())
        assert set(blocks) == {'evidence'}
        assert len(blocks['evidence']) == len(item['publicFiles'])
        for block, file in zip(blocks['evidence'], item['publicFiles']):
            native = root / 'snapshots' / identifier / file['path']
            assert block['content'] == f"FILE {file['path']}\n{native.read_bytes().decode('utf-8')}"
        oracle = json.loads((root / 'evaluation' / identifier / 'oracle.json').read_text())
        assert module.prediction_scores([oracle], oracle) == {'CA': 1.0, 'FA': 1.0, 'JRA': 1.0}
        assert module.prediction_scores([{'fault_object': 'wrong', 'root_cause': 'wrong'}, oracle], oracle)['JRA'] == 0
    with tempfile.TemporaryDirectory() as temporary:
        subprocess.run([sys.executable, str(Path(__file__).with_name('build_dataset.py')),
                        '--upstream-root', str(upstream), '--version', manifest['version'],
                        '--output', str(Path(temporary) / 'repeat')], check=True, capture_output=True)
        assert digest(root / 'provenance/build.json') == digest(Path(temporary) / 'repeat/provenance/build.json')
    from ctxbench.dataset.provider import LocalDatasetPackage
    from ctxbench.benchmark.models import ExperimentDataset
    package = LocalDatasetPackage(ExperimentDataset(root=str(root)))
    for item in provenance:
        payload = package.get_context(item['instanceId'], 'diagnose_root_cause', 'blocks')
        assert payload.content
    print('PASS: hashes, raw content, both systems, native top-1 scoring, repeat build, generic package loading')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset-root', type=Path, required=True)
    parser.add_argument('--upstream-root', type=Path, required=True)
    args = parser.parse_args()
    check(args.dataset_root.resolve(), args.upstream_root.resolve())
