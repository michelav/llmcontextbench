"""Offline checks for the study; no execute/eval or network calls."""
import hashlib
import json
import os
import tempfile
from collections import defaultdict
from pathlib import Path

from ctxbench.adaptive.definition import load_adaptive_experiment
from ctxbench.adaptive.policy import resolve_policy
from ctxbench.adaptive.workflow import AdaptiveWorkflow

HOME = Path(__file__).resolve().parents[1]

def main():
    prepared = HOME / 'prepared'
    checksums = json.loads((prepared / 'checksums.json').read_text())
    for name, expected in checksums.items():
        assert hashlib.sha256((prepared / name).read_bytes()).hexdigest() == expected, name
    selection = json.loads((prepared / 'selection.json').read_text())
    cal = {r['instanceId'] for r in selection['calibration']}
    pilot = {r['instanceId'] for r in selection['pilot']}
    assert len(cal) == 12 and len(pilot) == 24 and not cal & pilot
    groups = defaultdict(list)
    definitions = []
    outputs = set()
    for path in sorted((prepared / 'definitions').glob('*.json')):
        d = load_adaptive_experiment(path)
        arm = path.stem.split('--')[1]
        if arm.startswith('static-'):
            selected = arm.removeprefix('static-')
            assert set(d.candidates) == {selected}
            assert set(d.configurations) == {selected}
            if selected != 'provider':
                assert 'mcp_server' not in d.execution_options
        else:
            assert set(d.candidates) == {'inline', 'local', 'provider'}
        resolve_policy(d.policy['ref'], d.policy.get('params', {}), base_dir=path.parent)
        rows = list(d.workload['requests'])
        assert len(rows) == len({r['requestId'] for r in rows})
        assert all('labels' not in r for r in rows)
        name = path.stem.split('--')[0]
        assert {r['instanceId'] for r in rows} == (cal if name == 'calibration' else pilot)
        groups[name].append(rows)
        out = (d.base_dir / d.output).resolve()
        assert out not in outputs
        outputs.add(out)
        definitions.append((path, d))
    assert len(definitions) == 57
    for name, rows in groups.items():
        assert len(rows) == (3 if name == 'calibration' else 6)
        assert all(r == rows[0] for r in rows)
    # Force non-secret, non-routable placeholders even if the shell has real credentials.
    saved = {k: os.environ.get(k) for k in ['CLOUD_OPSBENCH_MCP_URL', 'CLOUD_OPSBENCH_AUTHORIZATION']}
    try:
        for key in saved:
            os.environ.pop(key, None)
        from ctxbench.util.env import resolve_plan_params
        for path, definition in definitions:
            if path.stem.endswith(('--static-inline', '--static-local')):
                resolve_plan_params(dict(definition.execution_options))
        inline = next(d for p, d in definitions if p.stem == 'calibration--static-inline')
        with tempfile.TemporaryDirectory(prefix='cloudops-inline-no-mcp-') as tmp:
            outcome = AdaptiveWorkflow().plan(inline, output=Path(tmp) / 'plan')
            print(outcome.summary)
        os.environ['CLOUD_OPSBENCH_MCP_URL'] = 'https://example.invalid/incidents/{instance_id}/surfaces/diagnostic/mcp'
        os.environ['CLOUD_OPSBENCH_AUTHORIZATION'] = 'offline-validation-only'
        chosen = next(d for p, d in definitions if p.stem == 'mixed-s391--adaptive-tokens')
        with tempfile.TemporaryDirectory(prefix='cloudops-study-validation-') as tmp:
            outcome = AdaptiveWorkflow().plan(chosen, output=Path(tmp) / 'plan')
            assert (Path(tmp) / 'plan/adaptive-plan.json').exists()
            print(outcome.summary)
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    print('PASS: 57 schemas/policies; checksums; disjoint samples; paired workloads; unique destinations; inline calibration planned without MCP environment; adaptive plan covering 24 incidents and three candidates.')

if __name__ == '__main__':
    main()
