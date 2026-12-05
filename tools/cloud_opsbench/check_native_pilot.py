#!/usr/bin/env python3
"""Validate both native cases, privacy boundaries and deterministic rendering offline."""
import argparse
import json
from pathlib import Path
import tempfile

from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
from ctxbench.dataset.package import DatasetPackage
from ctxbench.dataset.provider import LocalDatasetPackage
from ctxbench.runtime.runtime import _context_to_text
from build_dataset import digest


def check(root: Path) -> None:
    package = CloudOpsBenchDatasetAdapter(root)
    assert isinstance(package, DatasetPackage)
    assert not (root / 'context').exists()
    manifest = json.loads((root / 'cloudopsbench.manifest.json').read_text())
    if manifest['schemaVersion'] == 2:
        generic = LocalDatasetPackage.from_dataset(package.dataset_paths)
        assert generic.list_task_ids() == package.list_task_ids()
        assert generic.list_instance_ids() == package.list_instance_ids()
        for task_id in package.list_task_ids():
            assert generic.get_task(task_id) == package.get_task(task_id)
            for identifier in package.list_instance_ids():
                assert generic.get_task_instance(identifier, task_id) == package.get_task_instance(identifier, task_id)
    hashes = json.loads((root / 'provenance/build.json').read_text())['files']
    for name, expected in hashes.items():
        assert digest(root / name) == expected
    assert manifest['vocabularySource']['metadataCount'] == 754
    assert len(manifest['rootCauseVocabulary']) == 57
    assert len(package.list_instance_ids()) == 2
    assert {item['caseKey'].split('/')[0] for item in manifest['instances']} == {'boutique', 'trainticket'}
    task_id = package.list_task_ids()[0]
    instructions = package.dataset_instructions()
    rows = []
    for item in manifest['instances']:
        identifier = item['instanceId']
        case = root / 'benchmark' / item['caseKey']
        payload = package.get_context(identifier, task_id, 'json')
        assert set(payload.content) <= {'raw_data', 'code'}
        files = 0
        for family, tree in payload.content.items():
            for path in sorted((case / family).rglob('*')):
                if not path.is_file():
                    continue
                files += 1
                value = tree
                for part in path.relative_to(case / family).parts:
                    value = value[part]
                text = path.read_bytes().decode('utf-8')
                assert value == (json.loads(text) if family == 'raw_data' and path.suffix == '.json' else text)
        rendered = _context_to_text(payload.content)
        assert rendered == _context_to_text(package.get_context(identifier, task_id, 'json').content)
        assert item['caseKey'] not in rendered
        assert 'tool_cache.json' not in payload.content and 'metadata.json' not in payload.content
        assert package.get_evidence(identifier, task_id).evidence == payload.content
        assert package.get_oracle(identifier, task_id) == json.loads((case / 'metadata.json').read_text())['result']
        assert package.dataset_instructions() == instructions
        rows.append({'system': item['caseKey'].split('/')[0], 'publicFiles': files,
                     'contextBytes': len(rendered.encode()), 'instructionBytes': len(instructions.encode()),
                     'tokenProvenance': 'unavailable'})
    for identifier, task, representation in [('unknown', task_id, 'json'),
                                              (manifest['instances'][0]['instanceId'], 'unknown', 'json'),
                                              (manifest['instances'][0]['instanceId'], task_id, 'blocks')]:
        try:
            package.get_context(identifier, task, representation)
        except (KeyError, ValueError):
            pass
        else:
            raise AssertionError('Invalid request unexpectedly accepted')
    with tempfile.TemporaryDirectory() as temporary:
        target = Path(temporary)
        bad = dict(manifest)
        bad['instances'] = [{'instanceId': 'bad', 'caseKey': '../../escape'}]
        (target / 'cloudopsbench.manifest.json').write_text(json.dumps(bad))
        try:
            CloudOpsBenchDatasetAdapter(target)
        except ValueError:
            pass
        else:
            raise AssertionError('Escaping native path accepted')
    print(json.dumps({'status': 'passed', 'representation': 'native-json-v1', 'cases': rows}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset-root', type=Path, required=True)
    args = parser.parse_args()
    check(args.dataset_root.resolve())
