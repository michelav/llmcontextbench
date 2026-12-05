"""Native top-1 outcome validation through the existing deterministic extension."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time

from ctxbench.benchmark.models import EvaluationItemResult, EvaluationTrialResult, EvaluationRunSummary
from .package import CloudOpsBenchDatasetAdapter
from .upstream import REVISION


def evaluate_configured_response(result):
    upstream = os.environ.get('CLOUD_OPSBENCH_UPSTREAM')
    if not upstream:
        raise ValueError('Cloud-OpsBench scoring requires CLOUD_OPSBENCH_UPSTREAM')
    started = time.perf_counter()
    package = CloudOpsBenchDatasetAdapter(result.dataset.materialized_path or result.dataset.origin)
    if package._manifest['upstream']['revision'] != REVISION:
        raise ValueError('Dataset and evaluator revisions differ')
    case = package._case(result.instanceId, result.taskId)
    oracle = package.get_oracle(result.instanceId, result.taskId)
    label = package._root / 'process-label' / case.relative_to(package._root / 'benchmark') / 'milestone.json'
    if json.loads(label.read_text())['result'] != oracle:
        raise ValueError('Cloud-OpsBench oracle differs from process label')
    scored = {'metrics': None, 'reason': 'Execution did not succeed'}
    status = 'skipped'
    if result.status == 'success':
        completed = subprocess.run([sys.executable, "-m", "ctxbench.adapters.cloud_opsbench.scorer_worker"], input=json.dumps({
            'upstream': upstream, 'oracle': oracle, 'response': result.response}),
            capture_output=True, text=True, check=False)
        if completed.returncode:
            raise RuntimeError(f"Cloud-OpsBench scorer infrastructure failed: {completed.stderr.strip()}")
        scored = json.loads(completed.stdout)
        status = 'error' if scored.get('error') else 'evaluated'
    metrics = scored['metrics']
    item = EvaluationItemResult(
        experimentId=result.experimentId, trialId=result.trialId, dataset=result.dataset,
        taskId=result.taskId, instanceId=result.instanceId, taskStatement=result.taskStatement,
        metadata=result.metadata, evaluationMode='deterministic', status=status,
        responseId=result.responseId, requestId=result.requestId, executionId=result.executionId)
    evaluated = EvaluationTrialResult(
        experimentId=result.experimentId, trialId=result.trialId, dataset=result.dataset,
        taskId=result.taskId, metadata=result.metadata, items=[item],
        summary=EvaluationRunSummary(itemCount=1), responseId=result.responseId,
        requestId=result.requestId, executionId=result.executionId)
    item.evaluationMethod = 'cloud-opsbench-scorer'
    item.details = {'outcome': {'passed': bool(metrics['JRA']) if metrics else None},
                    'metrics': metrics, 'metricProvenance': 'derived' if metrics else 'unavailable',
                    'scorerRevision': REVISION, **{k: v for k, v in scored.items() if k != 'metrics'}}
    item.evaluationDurationMs = round((time.perf_counter() - started) * 1000)
    return evaluated


METRICS = ('CA', 'FA', 'JRA')


def comparison_dimensions(dataset, instance_id):
    root = dataset.get('materializedPath') or dataset.get('origin')
    if not root:
        return {'system': 'unknown'}
    manifest = json.loads((Path(root) / 'cloudopsbench.manifest.json').read_text())
    binding = next(row for row in manifest['instances'] if row['instanceId'] == instance_id)
    return {'system': binding['caseKey'].split('/')[0]}
