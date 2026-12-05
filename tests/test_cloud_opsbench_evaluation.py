import json
import os
from pathlib import Path

import pytest

from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
from ctxbench.adapters.cloud_opsbench.evaluation import evaluate_configured_response
from ctxbench.benchmark.results import serialize_evaluation_result
from tests.test_repoqa_evaluation import _trial


@pytest.mark.parametrize('mode,expected', [('correct', (1,1,1)), ('component', (1,0,0)),
                                          ('cause', (0,1,0)), ('second', (0,0,0)),
                                          ('empty', (0,0,0)), ('malformed', None)])
def test_native_scoring(mode, expected):
    assert os.environ.get('CLOUD_OPSBENCH_UPSTREAM'), 'Integration requires CLOUD_OPSBENCH_UPSTREAM'
    root = Path('datasets/cloud-opsbench/native-v2')
    package = CloudOpsBenchDatasetAdapter(root)
    for identifier in package.list_instance_ids():
        oracle = package.get_oracle(identifier, 'diagnose_root_cause')
        pred = dict(oracle)
        if mode in ('cause', 'second'):
            pred['fault_object'] = 'wrong'
        if mode in ('component', 'second'):
            pred['root_cause'] = 'wrong'
        predictions = [pred, oracle] if mode == 'second' else [pred]
        if mode == 'malformed':
            predictions = [None]
        response = '' if mode == 'empty' else json.dumps({'top_3_predictions': predictions})
        trial = _trial(root, response=response)
        trial.taskId = 'diagnose_root_cause'
        trial.instanceId = identifier
        item = serialize_evaluation_result(evaluate_configured_response(trial))
        metrics = item['details']['metrics']
        assert (tuple(metrics.values()) if metrics else None) == expected
        assert item['status'] == ('error' if expected is None else 'evaluated')


def test_comparison_keeps_unsuccessful_and_unscored_requests(tmp_path):
    from ctxbench.metrics.comparison import build_comparison
    trials = [{'trialId': str(i), 'configurationId': 'inline', 'validationType': 'cloud-opsbench-scorer'} for i in range(3)]
    responses = [{'trialId': '0', 'status': 'success'}, {'trialId': '1', 'status': 'failed'}]
    evaluations = [{'trialId': '0', 'evaluationMethod': 'cloud-opsbench-scorer', 'status': 'evaluated',
                    'details': {'metrics': {'CA': 1, 'FA': 0, 'JRA': 0}}}]
    for filename, records in [('trials.jsonl', trials), ('responses.jsonl', responses), ('evals.jsonl', evaluations)]:
        (tmp_path / filename).write_text(''.join(json.dumps(r)+'\n' for r in records))
    rows, groups = build_comparison([tmp_path])
    assert len(rows) == 3
    group = next(g for g in groups if g['system'] == 'all')
    assert group['scheduled'] == 3
    assert group['delivered'] == 1
    assert group['CAScheduledRate'] == 1/3
    assert group['CAScoredRate'] == 1
    assert group['JRAConfirmedCount'] == 0


def test_native_parser_normalization_and_integrity(monkeypatch, tmp_path):
    import subprocess
    import sys
    upstream = os.environ['CLOUD_OPSBENCH_UPSTREAM']
    package = CloudOpsBenchDatasetAdapter('datasets/cloud-opsbench/native-v2')
    oracle = package.get_oracle(package.list_instance_ids()[0], 'diagnose_root_cause')
    normalized = {key: '  ' + value.upper() + '  ' for key, value in oracle.items()}
    request = {'upstream': upstream, 'oracle': oracle,
               'response': '```json\n' + json.dumps({'top_3_predictions': [normalized]}) + '\n```'}
    completed = subprocess.run([sys.executable, '-m', 'ctxbench.adapters.cloud_opsbench.scorer_worker'],
                               input=json.dumps(request), capture_output=True, text=True, check=True)
    assert json.loads(completed.stdout)['metrics'] == {'CA': 1, 'FA': 1, 'JRA': 1}
    request['upstream'] = str(tmp_path)
    failed = subprocess.run([sys.executable, '-m', 'ctxbench.adapters.cloud_opsbench.scorer_worker'],
                            input=json.dumps(request), capture_output=True, text=True)
    assert failed.returncode != 0


def test_comparison_commands_agree(tmp_path):
    from ctxbench.metrics.comparison import write_comparison
    source = tmp_path / 'run'
    source.mkdir()
    (source / 'trials.jsonl').write_text(json.dumps({'trialId': 'a', 'validationType': 'cloud-opsbench-scorer'})+'\n')
    write_comparison([source], tmp_path / 'metrics')
    write_comparison([source], tmp_path / 'export')
    for name in ('scorer_requests.csv', 'scorer_comparison.csv'):
        assert (tmp_path / 'metrics' / name).read_bytes() == (tmp_path / 'export' / name).read_bytes()


def test_adaptive_comparison_preserves_plan_and_attempt_costs(tmp_path, monkeypatch):
    from ctxbench.metrics.comparison import build_comparison
    import ctxbench.metrics.adaptive as adaptive
    plan = {'requests': [{'requestId': str(i), 'validationType': 'cloud-opsbench-scorer'} for i in range(3)],
            'policy': {'id': 'fallback'}}
    (tmp_path / 'adaptive-plan.json').write_text(json.dumps(plan))
    (tmp_path / 'manifest.json').write_text('{}')
    (tmp_path / 'responses.jsonl').write_text(json.dumps({'requestId': '0', 'responseId': 'r0', 'status': 'success'})+'\n')
    monkeypatch.setattr(adaptive, 'build_adaptive_metrics', lambda root: ([
        {'requestId': '0', 'generationTotalTokens': 30, 'generationTotalTokensProvenance': 'derived',
         'requestDurationMs': 25, 'requestDurationProvenance': 'measured'}], []))
    rows, groups = build_comparison([tmp_path])
    assert len(rows) == 3
    assert rows[0]['generationTotalTokens'] == 30
    assert rows[1]['generationTotalTokens'] is None
    total = next(g for g in groups if g['system'] == 'all')
    assert total['scheduled'] == 3
    assert total['generationTotalTokensKnownCount'] == 1
    assert total['generationTotalTokensKnownSum'] == 30


def test_benchmark_comparison_sums_all_attempts(tmp_path, monkeypatch):
    import ctxbench.benchmark.execution_records as records
    from ctxbench.metrics.comparison import build_comparison
    (tmp_path / 'trials.jsonl').write_text(json.dumps({'trialId': 'x'})+'\n')
    monkeypatch.setattr(records, 'attempts_for_trial', lambda root, trial_id: [
        {'result': {'usage': {'totalTokens': 12}, 'timing': {'durationMs': 4}}},
        {'result': {'usage': {'totalTokens': 20}, 'timing': {'durationMs': 6}}}])
    rows, _ = build_comparison([tmp_path])
    assert rows[0]['generationTotalTokens'] == 32
    assert rows[0]['generationDurationMs'] == 10
    assert rows[0]['generationDurationProvenance'] == 'derived'
    assert rows[0]['requestDurationMs'] is None
    assert rows[0]['requestDurationProvenance'] == 'unavailable'
