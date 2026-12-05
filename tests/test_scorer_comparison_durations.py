"""Duration contracts for the optional comparison CSVs."""
import csv
import json
from types import SimpleNamespace

import pytest

from ctxbench.metrics.adaptive import _generation_duration
from ctxbench.metrics.comparison import build_comparison


def write_rows(root, name, rows):
    (root / name).write_text(''.join(json.dumps(row) + '\n' for row in rows))


@pytest.mark.parametrize('durations,expected,provenance', [
    ([4, 6], 10, 'derived'), ([0], 0, 'measured'),
    ([4, None], None, 'unavailable'), ([], None, 'unavailable'),
])
@pytest.mark.parametrize('workflow', ['benchmark', 'adaptive'])
def test_common_generation_scope(tmp_path, monkeypatch, workflow, durations, expected, provenance):
    import ctxbench.metrics.adaptive as adaptive
    import ctxbench.benchmark.execution_records as benchmark
    attempts = [{'result': {'timing': {'durationMs': value}}} for value in durations]
    if workflow == 'benchmark':
        write_rows(tmp_path, 'trials.jsonl', [{'trialId': 'x'}])
        monkeypatch.setattr(benchmark, 'attempts_for_trial', lambda *args: attempts)
    else:
        (tmp_path / 'adaptive-plan.json').write_text(json.dumps({
            'policy': {'id': 'static'}, 'requests': [{'requestId': 'x'}]}))
        (tmp_path / 'manifest.json').write_text('{}')
        monkeypatch.setattr(adaptive, 'build_adaptive_metrics', lambda root: ([{
            'requestId': 'x', **_generation_duration(attempts),
            'requestDurationMs': 50, 'requestDurationProvenance': 'measured'}], []))
    rows, groups = build_comparison([tmp_path])
    row = rows[0]
    assert row['generationDurationMs'] == expected
    assert row['generationDurationProvenance'] == provenance
    assert row['requestDurationMs'] == (50 if workflow == 'adaptive' else None)
    assert row['requestDurationProvenance'] == ('measured' if workflow == 'adaptive' else 'unavailable')
    assert row['delivered'] is False
    group = next(g for g in groups if g['system'] == 'all')
    assert group['scheduled'] == 1
    assert group['generationDurationMsKnownCount'] == (expected is not None)
    assert group['generationDurationMsKnownSum'] == expected
    assert group['generationDurationMsKnownMean'] == expected


def test_historical_response_fallback_and_coverage(tmp_path):
    write_rows(tmp_path, 'trials.jsonl', [{'trialId': 'x'}, {'trialId': 'y'}])
    write_rows(tmp_path, 'responses.jsonl', [
        {'trialId': 'x', 'status': 'success', 'timing': {'durationMs': 12}}])
    rows, groups = build_comparison([tmp_path])
    assert rows[0]['generationDurationMs'] == 12
    assert rows[0]['generationDurationProvenance'] == 'measured'
    assert rows[1]['generationDurationMs'] is None
    assert all(row['requestDurationMs'] is None for row in rows)
    group = next(g for g in groups if g['system'] == 'all')
    assert group['generationDurationMsKnownCount'] == 1
    assert group['generationDurationMsKnownMean'] == 12
    assert group['requestDurationMsKnownCount'] == 0
    assert group['requestDurationMsKnownSum'] is None


def test_interrupted_adaptive_request_duration_unavailable(tmp_path, monkeypatch):
    import ctxbench.metrics.adaptive as adaptive
    (tmp_path / 'adaptive-plan.json').write_text(json.dumps({
        'policy': {}, 'requests': [{'requestId': 'x'}]}))
    (tmp_path / 'manifest.json').write_text('{}')
    (tmp_path / 'adaptive-records').mkdir()
    (tmp_path / 'adaptive-records/x.json').write_text(json.dumps({'requestId': 'x', 'interrupted': True}))
    monkeypatch.setattr(adaptive, 'build_adaptive_metrics', lambda root: ([{
        'requestId': 'x', 'generationDurationMs': 15, 'generationDurationProvenance': 'derived',
        'requestDurationMs': 2, 'requestDurationProvenance': 'measured'}], []))
    rows, _ = build_comparison([tmp_path])
    assert rows[0]['generationDurationMs'] == 15
    assert rows[0]['requestDurationMs'] is None
    assert rows[0]['requestDurationProvenance'] == 'unavailable'


def test_metrics_and_export_commands_share_durations(tmp_path, monkeypatch):
    import ctxbench.commands.export as export
    import ctxbench.commands.metrics as metrics
    source = tmp_path / 'run'
    source.mkdir()
    write_rows(source, 'trials.jsonl', [{'trialId': 'x'}, {'trialId': 'missing'}])
    write_rows(source, 'responses.jsonl', [{'trialId': 'x', 'timing': {'durationMs': 9}}])
    monkeypatch.setattr(export, '_prepare', lambda root: None)
    monkeypatch.setattr(metrics.registry, 'for_run', lambda root: SimpleNamespace(prepare_responses=lambda root: None))
    assert metrics.metrics_command([str(source)], scorer_comparison=True, output=str(tmp_path / 'metrics')) == 0
    assert export.export_command(str(source / 'evals.jsonl'), scorer_comparison=True, output=str(tmp_path / 'export')) == 0
    for name in ('scorer_requests.csv', 'scorer_comparison.csv'):
        assert (tmp_path / 'metrics' / name).read_bytes() == (tmp_path / 'export' / name).read_bytes()
    with (tmp_path / 'metrics/scorer_requests.csv').open() as stream:
        row = next(csv.DictReader(stream))
    assert row['generationDurationMs'] == '9'
    assert row['requestDurationMs'] == ''
