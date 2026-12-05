"""Small offline Git/HF fixtures for full-release reconciliation gates."""
import hashlib
import importlib
import json
from pathlib import Path
import subprocess

import pytest


@pytest.fixture
def inventory(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'tools/cloud_opsbench'))
    module = importlib.import_module('reconcile_inventory')
    source, hf, config = (tmp_path / name for name in ('git', 'hf', 'config'))
    for root in (source, hf, config):
        root.mkdir()
    def git(*args):
        return subprocess.check_output(['git', '-C', str(source), *args], text=True).strip()
    git('init', '-q')
    key = 'boutique/admission/1'
    metadata = {'namespace': 'boutique', 'query': 'Investigate', 'difficulty': 'medium',
                'result': {'fault_object': 'app/a', 'root_cause': 'cause', 'fault_taxonomy': 'Admission_Fault'}}
    row = {'case_key': key, 'case_id': '1', 'system': 'boutique', 'category': 'admission',
           'metadata_path': f'benchmark/{key}/metadata.json',
           'milestone_path': f'process-label/{key}/milestone.json',
           'tool_cache_path': f'benchmark/{key}/tool_cache.json',
           'trajectory_paths': [f'golden-trajectory/{key}/path1.json'],
           **{k: metadata[k] for k in ('namespace', 'query', 'difficulty')}, **metadata['result']}
    for name, value in {row['metadata_path']: metadata, row['milestone_path']: {'result': metadata['result']},
                        row['tool_cache_path']: {}, row['trajectory_paths'][0]: {},
                        f'benchmark/{key}/raw_data/events.json': {'records': [1]}}.items():
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
    (source / 'benchmark/boutique/.DS_Store').write_bytes(b'fixture sidecar')
    (source / 'LICENSE').write_text('fixture license')
    git('add', '.')
    git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.org', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
    revision = git('rev-parse', 'HEAD')
    manifest = {'source_commit': revision, 'files': [
        {'path': p.relative_to(source).as_posix(), 'size_bytes': p.stat().st_size,
         'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
        for p in source.rglob('*') if p.is_file() and '.git' not in p.parts]}
    release = {'source_commit': revision, 'distribution_version': 'fixture', 'case_count': 1,
               'cases_by_system': {'boutique': 1}, 'cases_by_system_category': {'boutique/admission': 1},
               'source_tree_ids': {f: git('rev-parse', f'HEAD:{f}') for f in module.FAMILIES}}
    for name, value in [('manifest.json', manifest), ('release.json', release)]:
        (hf / name).write_text(json.dumps(value))
    (hf / 'index.jsonl').write_text(json.dumps(row) + '\n')
    (hf / 'README.md').write_text('fixture')
    (config / 'source.json').write_text(json.dumps({'revision': revision, 'datasetId': 'ctxbench/cloud-opsbench'}))
    monkeypatch.setattr(module, 'HERE', config)
    def lock():
        pin = {'distributionVersion': 'fixture', 'repository': 'fixture', 'revision': 'fixture',
               'files': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in hf.iterdir()}}
        (config / 'hf-source.json').write_text(json.dumps(pin))
    lock()
    return module, source, hf, row, lock


def test_exact_inventory_and_stable_report(inventory):
    module, source, hf, row, _ = inventory
    first = module.reconcile(source, hf)
    assert first == module.reconcile(source, hf)
    report, cases = first
    assert cases == [row['case_key']]
    assert report['status'] == 'verified'
    assert report['nativeFileCount'] == 5
    assert report['divergences'] == []


@pytest.mark.parametrize('change', ['duplicate', 'query', 'oracle', 'missing', 'hash', 'revision'])
def test_reconciliation_rejects_divergences(inventory, change):
    module, source, hf, row, lock = inventory
    if change == 'duplicate':
        (hf / 'index.jsonl').write_text((json.dumps(row) + '\n') * 2)
    elif change == 'query':
        row['query'] = 'different'
        (hf / 'index.jsonl').write_text(json.dumps(row) + '\n')
    elif change == 'revision':
        path = hf / 'release.json'
        data = json.loads(path.read_text()); data['source_commit'] = 'wrong'
        path.write_text(json.dumps(data))
    elif change == 'hash':
        (hf / 'README.md').write_text('tampered')
        with pytest.raises(ValueError, match='hash mismatch'):
            module.reconcile(source, hf)
        return
    elif change == 'missing':
        (source / row['milestone_path']).unlink()
    else:
        path = source / row['milestone_path']
        path.write_text(json.dumps({'result': {'fault_object': 'wrong', 'root_cause': 'cause'}}))
        # Commit a consistent synthetic distribution whose oracle join is wrong.
        def git(*args):
            return subprocess.check_output(['git', '-C', str(source), *args], text=True).strip()
        git('add', '.')
        git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.org',
            '-c', 'commit.gpgsign=false', 'commit', '-qm', 'changed label')
        revision = git('rev-parse', 'HEAD')
        config_path = module.HERE / 'source.json'
        config = json.loads(config_path.read_text()); config['revision'] = revision
        config_path.write_text(json.dumps(config))
        release_path = hf / 'release.json'
        release = json.loads(release_path.read_text()); release['source_commit'] = revision
        release['source_tree_ids'] = {f: git('rev-parse', f'HEAD:{f}') for f in module.FAMILIES}
        release_path.write_text(json.dumps(release))
        manifest_path = hf / 'manifest.json'
        manifest = json.loads(manifest_path.read_text()); manifest['source_commit'] = revision
        entry = next(r for r in manifest['files'] if r['path'] == row['milestone_path'])
        entry.update(size_bytes=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        manifest_path.write_text(json.dumps(manifest))
        lock()
        with pytest.raises(ValueError, match='Oracle differs from process label'):
            module.reconcile(source, hf)
        return
    lock()
    with pytest.raises(ValueError):
        module.reconcile(source, hf)


def test_full_builder_preserves_sidecars_and_publishes_deterministically(inventory, monkeypatch, tmp_path):
    import shutil
    module, source, hf, row, _ = inventory
    builder = importlib.import_module('build_native_dataset')
    tools = Path(builder.__file__).parent
    config = module.HERE
    for name in ('build_native_dataset.py', 'build_dataset.py', 'reconcile_inventory.py', 'check_native_release.py'):
        shutil.copyfile(tools / name, config / name)
    monkeypatch.setattr(builder, 'HERE', config)
    output = tmp_path / 'release'
    builder.build(source, output, 'test-full', tmp_path / 'unused', hf)
    before = {p.relative_to(output): p.read_bytes() for p in output.rglob('*') if p.is_file()}
    assert (output / 'benchmark/boutique/.DS_Store').read_bytes() == b'fixture sidecar'
    builder.build(source, output, 'test-full', tmp_path / 'unused', hf)
    assert before == {p.relative_to(output): p.read_bytes() for p in output.rglob('*') if p.is_file()}
    (output / 'benchmark/boutique/.DS_Store').write_bytes(b'tampered')
    with pytest.raises(ValueError, match='Existing release differs'):
        builder.build(source, output, 'test-full', tmp_path / 'unused', hf)
