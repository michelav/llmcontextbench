"""Opt-in named scorer comparisons over the complete scheduled workload."""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

from ctxbench.util.jsonl import read_jsonl


def optional_rows(path):
    return read_jsonl(path) if path.exists() else []


def identity(row):
    return row.get('requestId') or row.get('responseId') or row.get('trialId')


def build_comparison(roots):
    rows = []
    if len({str(Path(value).resolve()) for value in roots}) != len(roots):
        raise ValueError('Duplicate comparison input directories')
    for value in roots:
        root = Path(value)
        adaptive = (root / 'adaptive-plan.json').exists()
        evaluations = {identity(r): r for r in optional_rows(root / 'evals.jsonl')}
        if adaptive:
            from ctxbench.adaptive.artifacts import load_adaptive_request_records
            from ctxbench.metrics.adaptive import build_adaptive_metrics
            plan = json.loads((root / 'adaptive-plan.json').read_text())
            scheduled = plan['requests']
            measured, _ = build_adaptive_metrics(root)
            costs = {r['requestId']: r for r in measured}
            request_records = load_adaptive_request_records(root)
            group = json.dumps(plan['policy'], sort_keys=True)
        else:
            scheduled = optional_rows(root / 'trials.jsonl')
            costs = {}
        responses = {identity(r): r for r in optional_rows(root / 'responses.jsonl')}
        if not scheduled:
            raise ValueError(f'No scheduled workload found in {root}')
        for task in scheduled:
            key = identity(task)
            response = responses.get(key, {})
            evaluation = evaluations.get(key, {})
            if adaptive and evaluation.get('responseId') != response.get('responseId'):
                evaluation = {}
            method = evaluation.get('evaluationMethod')
            from ctxbench.adapters.registry import get_metric_descriptors
            descriptors = get_metric_descriptors().get(method or task.get('validationType'), ())
            metric_values = (evaluation.get('details') or {}).get('metrics') or {}
            scored = evaluation.get('status') == 'evaluated' and bool(descriptors)
            cost = costs.get(key, {})
            usage = response.get('usage') or {}
            tokens = cost.get('generationTotalTokens') if adaptive else usage.get('totalTokens')
            if not adaptive:
                from ctxbench.benchmark.execution_records import attempts_for_trial
                attempts = [attempt.get('result') or {} for attempt in attempts_for_trial(root, str(key))]
                if attempts:
                    totals = [(a.get('usage') or {}).get('totalTokens') for a in attempts]
                    tokens = sum(totals) if all(isinstance(v, int) for v in totals) else None
            if adaptive:
                generation = {
                    'generationDurationMs': cost.get('generationDurationMs'),
                    'generationDurationProvenance': cost.get('generationDurationProvenance', 'unavailable'),
                }
                duration = cost.get('requestDurationMs')
                duration_provenance = cost.get('requestDurationProvenance', 'unavailable')
                # A resumed ledger clock can cover only the resumed invocation.
                if request_records.get(key, {}).get('interrupted'):
                    duration = None
                    duration_provenance = 'unavailable'
                if duration is None:
                    duration_provenance = 'unavailable'
            else:
                from ctxbench.metrics.adaptive import _generation_duration
                generation_attempts = [{'result': attempt} for attempt in attempts]
                if not generation_attempts and response:
                    generation_attempts = [{'result': response}]
                generation = _generation_duration(generation_attempts)
                # Attempt timestamps do not delimit the full request lifecycle.
                duration = None
                duration_provenance = 'unavailable'
            metadata = task.get('metadata') or {}
            record = {
                'source': str(root), 'id': key, 'instanceId': task.get('instanceId'),
                'taskId': task.get('taskId'), 'workflow': 'adaptive' if adaptive else 'benchmark',
                'group': group if adaptive else task.get('configurationId', metadata.get('configurationId')),
                'strategy': response.get('strategy', task.get('strategy')),
                'delivered': bool(response) and response.get('status') == 'success',
                'evaluationStatus': evaluation.get('status'), 'evaluationMethod': method or task.get('validationType'),
                'generationTotalTokens': tokens,
                'tokenProvenance': cost.get('generationTotalTokensProvenance', 'unavailable') if adaptive else (response.get('metricsSummary') or {}).get('totalTokensProvenance', 'unavailable'),
                **generation,
                'requestDurationMs': duration,
                'requestDurationProvenance': duration_provenance,
            }
            if not adaptive and attempts:
                record['tokenProvenance'] = 'derived' if tokens is not None else 'unavailable'
            from ctxbench.adapters.registry import get_comparison_dimensions
            dataset = task.get('dataset') or response.get('dataset') or {}
            if adaptive and not dataset:
                dataset = json.loads((root / 'manifest.json').read_text()).get('dataset') or {}
            record.update(get_comparison_dimensions(dataset, task.get('instanceId')))
            for name in descriptors:
                record[name] = metric_values.get(name) if scored else None
            rows.append(record)
    groups = defaultdict(list)
    for row in rows:
        for system in dict.fromkeys([row['system'], 'all']):
            groups[(row['source'], row['group'], system)].append(row)
    aggregates = []
    for (source, group, system), items in groups.items():
        n = len(items)
        delivered = sum(r['delivered'] for r in items)
        result = {'source': source, 'group': group, 'system': system, 'scheduled': n,
                  'delivered': delivered, 'deliveryRate': delivered / n, 'metricProvenance': 'derived'}
        names = sorted({k for r in items for k in get_metric_descriptors().get(r['evaluationMethod'], ())})
        for name in names:
            values = [r[name] for r in items if r.get(name) is not None]
            result.update({name + 'ScoredCount': len(values), name + 'ConfirmedCount': sum(values),
                           name + 'ScoredRate': sum(values) / len(values) if values else None,
                           name + 'ScheduledRate': sum(values) / n,
                           name + 'EvaluationCoverage': len(values) / delivered if delivered else None})
        for field in ('generationTotalTokens', 'generationDurationMs', 'requestDurationMs'):
            values = [r[field] for r in items if r[field] is not None]
            result[field + 'KnownCount'] = len(values)
            result[field + 'KnownSum'] = sum(values) if values else None
            result[field + 'KnownMean'] = sum(values) / len(values) if values else None
        aggregates.append(result)
    return rows, aggregates


def write_comparison(roots, output):
    rows, aggregates = build_comparison(roots)
    target = Path(output)
    target.mkdir(parents=True, exist_ok=True)
    for filename, records in [('scorer_requests.csv', rows), ('scorer_comparison.csv', aggregates)]:
        fields = list(dict.fromkeys(k for row in records for k in row))
        with (target / filename).open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(records)
