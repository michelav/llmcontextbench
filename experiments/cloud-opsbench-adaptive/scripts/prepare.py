"""Materialize definitions offline; never executes providers or overwrites outputs."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HOME = Path(__file__).resolve().parents[1]

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

def rank(seed, label, value):
    return hashlib.sha256(f'{seed}:{label}:{value}'.encode()).hexdigest()

def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')

def static_overrides(arm):
    if not arm.startswith('static-'):
        return {}
    selected = arm.removeprefix('static-')
    removed = {c: None for c in ('inline', 'local', 'provider') if c != selected}
    result = {'candidates': removed, 'configurations': removed}
    if selected != 'provider':
        result['execution'] = {'options': {'mcp_server': None}}
    return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=Path, default=ROOT / 'outputs/cloud-opsbench/canonical-v2-prompts-o200k/initial-inputs.jsonl')
    parser.add_argument('--destination', type=Path, default=HOME / 'prepared')
    args = parser.parse_args()
    if args.destination.exists():
        raise SystemExit('Destination exists; use a new destination to preserve artifacts.')
    rows = []
    with args.profile.open() as stream:
        for line in stream:
            r = json.loads(line)
            if r['strategy'] == 'inline' and r['surface'] == 'full':
                rows.append({k: r[k] for k in ('instanceId', 'system', 'initialContentBytes')})
    assert len(rows) == 754 and len({r['instanceId'] for r in rows}) == 754
    calibration, pilot = [], []
    for system, expected in [('boutique', 550), ('trainticket', 204)]:
        pool = sorted((r for r in rows if r['system'] == system), key=lambda r: (r['initialContentBytes'], r['instanceId']))
        assert len(pool) == expected, (system, len(pool))
        for band in range(3):
            group = pool[len(pool)*band//3:len(pool)*(band+1)//3]
            selected = sorted(group, key=lambda r: rank(391, f'{system}:{band}', r['instanceId']))[:6]
            calibration.extend(selected[:2])
            pilot.extend(selected[2:])
    assert not {r['instanceId'] for r in calibration} & {r['instanceId'] for r in pilot}
    dest = args.destination.resolve()
    # Shared config remains outside generated artifacts and is inherited explicitly.
    import os
    base = os.path.relpath(HOME / 'config/base.json', dest / 'workloads')
    policies = {
        **{f'static-{c}': {'ref': 'static', 'params': {'candidate': c}} for c in ('inline', 'local', 'provider')},
        'round-robin': {'ref': 'round_robin', 'params': {'candidates': ['inline', 'local', 'provider']}},
        **{name: {'ref': 'min_signal', 'params': {'signal': signal, 'statistic': 'mean', 'objective': 'min', 'min_samples': 2}}
           for name, signal in [('adaptive-tokens', 'total_tokens'), ('adaptive-latency', 'latency_ms')]}
    }
    def workload(name, selected, seed, arms):
        requests = [{'requestId': f'r-{i:04d}', 'taskId': 'diagnose_root_cause', 'instanceId': r['instanceId']} for i, r in enumerate(selected, 1)]
        write(dest / 'workloads' / f'{name}.json', {'extends': base, 'seed': seed, 'workload': {'requests': requests}})
        for arm in arms:
            write(dest / 'definitions' / f'{name}--{arm}.json', {
                'workflowKind': 'adaptive', 'schemaVersion': 4,
                'extends': f'../workloads/{name}.json', 'id': f'cloudops-{name}--{arm}',
                'output': f'../../runs/{name}--{arm}', 'policy': policies[arm],
                **static_overrides(arm)})
    workload('calibration', sorted(calibration, key=lambda r: rank(391, 'calibration', r['instanceId'])), 391, list(policies)[:3])
    for seed in (391, 392, 393):
        ordered = sorted(pilot, key=lambda r: (r['initialContentBytes'], r['instanceId']))
        bands = [sorted(ordered[i:i+8], key=lambda r: rank(seed, 'band', r['instanceId'])) for i in (0, 8, 16)]
        workloads = {
            'mixed': sorted(pilot, key=lambda r: rank(seed, 'mixed', r['instanceId'])),
            'rising': sum(bands, []),
            'recovery': bands[0][:4] + bands[1][:4] + bands[2] + bands[0][4:] + bands[1][4:]}
        for scenario, selected in workloads.items():
            workload(f'{scenario}-s{seed}', selected, seed, policies)
    write(dest / 'selection.json', {'selectionSeed': 391, 'profileSha256': digest(args.profile),
        'profileProvenance': json.loads(args.profile.with_name('provenance.json').read_text()),
        'selectionBasis': 'historical initialContentBytes; size proxy only, not current provider token usage',
        'calibration': calibration, 'pilot': pilot,
        'candidateOrder': ['inline', 'local', 'provider'], 'definitionCount': 57,
        'scheduledRequests': {'calibration': 36, 'oneScenarioOneSeed': 144, 'allPilotDefinitions': 1296}})
    write(dest / 'checksums.json', {str(p.relative_to(dest)): digest(p) for p in sorted(dest.rglob('*.json'))})
    print(f'Prepared 57 definitions at {dest}; no provider calls.')

if __name__ == '__main__':
    main()
