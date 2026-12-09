#!/usr/bin/env python3
"""Profile native initial model inputs offline using the normal runtime and strategies."""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import statistics
import tempfile

from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
from ctxbench.ai.engine import Engine
from ctxbench.ai.models.base import ModelAdapter, ModelResponse
from ctxbench.core.fingerprint import tree_digest
from ctxbench.core.provisioning import ProvisioningConfiguration
from ctxbench.dataset.tasks import render_task_template
from ctxbench.runtime import ProvisioningRuntime, RuntimeRequest


class CaptureModel(ModelAdapter):
    supports_tool_calling = True

    def generate(self, model_input, request, trace=None):
        self.model_input = model_input
        self.request = request
        return ModelResponse(text='offline capture')


def capture(package, identifier, strategy, operations=None):
    task_id = 'diagnose_root_cause'
    task = package.get_task(task_id)
    parameters = package.get_task_instance(identifier, task_id)['parameters']
    question = render_task_template(task.statement, parameters, task_id=task_id, instance_id=identifier)
    model = CaptureModel()
    engine = Engine()
    engine._models['mock'] = model
    runtime = ProvisioningRuntime(engine, package)
    result = runtime.execute(RuntimeRequest(
        task=question, task_id=task_id, instance_id=identifier, provider='mock', model_name='mock',
        configuration=ProvisioningConfiguration(strategy=strategy, representation='json', surface='full'),
        surface_spec={} if operations is None else {'operations': operations}, params={}))
    if result.ai_result.error:
        raise ValueError(result.ai_result.error)
    return model.model_input, model.request


def stats(values):
    values = sorted(values)
    return {'count': len(values), 'min': min(values), 'median': statistics.median(values),
            'p95': values[math.ceil(.95 * len(values)) - 1], 'max': max(values)}


def profile(root: Path, output: Path, upstream: Path | None = None, encoding: str | None = None):
    root, output = root.resolve(), output.resolve()
    if output.is_relative_to(root):
        raise ValueError('Profile output must be outside the dataset')
    if output.exists():
        raise ValueError('Use a fresh profile output directory')
    tokenizer = None
    tokenizer_version = None
    if encoding:
        import importlib.metadata
        import tiktoken
        tokenizer = tiktoken.get_encoding(encoding)
        tokenizer_version = importlib.metadata.version('tiktoken')
    package = CloudOpsBenchDatasetAdapter(root, upstream_root=upstream)
    manifest = json.loads((root / 'cloudopsbench.manifest.json').read_text())
    canonical = bool(manifest.get('evidenceMode'))
    variants = [('inline', 'full', None)]
    if canonical:
        from ctxbench.adapters.cloud_opsbench.diagnostic import DIAGNOSTIC_OPERATIONS
        operations = list(DIAGNOSTIC_OPERATIONS)
        if manifest['evidenceMode'] == 'suite-canonical-v2':
            operations += ['GetErrorLogs', 'GetClusterConfiguration']
        variants += [('local_function', 'diagnostic', operations),
                     ('local_function', 'evidence', ['ListEvidence', 'ReadEvidence'])]
    elif upstream:
        variants.append(('local_function', 'full', None))
    output.parent.mkdir(parents=True, exist_ok=True)
    groups = defaultdict(list)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.profile-') as temporary:
        staging = Path(temporary) / 'profile'
        staging.mkdir()
        with (staging / 'initial-inputs.jsonl').open('w') as stream:
            for index, incident in enumerate(manifest['instances'], 1):
                identifier, key = incident['instanceId'], incident['caseKey']
                native = root / 'benchmark' / key
                family_bytes = {family: sum(p.stat().st_size for p in (native / family).rglob('*') if p.is_file())
                                for family in ('raw_data', 'code')}
                if canonical:
                    family_bytes = defaultdict(int)
                    for path, text in package.get_context(identifier, 'diagnose_root_cause').content.items():
                        family = 'code' if path.startswith('code/') else 'logs' if path == 'logs.raw.json' else 'other'
                        family_bytes[family] += len(text.encode('utf-8'))
                for strategy, surface, operations in variants:
                    model_input, request = capture(package, identifier, strategy, operations)
                    schemas = json.dumps([tool.model_dump(mode='json') for tool in model_input.tools],
                                         ensure_ascii=False, sort_keys=True)
                    components = {'system': model_input.system_instruction or '', 'prompt': model_input.prompt,
                                  'context': request.context, 'task': request.question,
                                  'instructions': package.dataset_instructions(), 'toolSchemas': schemas}
                    sizes = {name + 'Bytes': len(text.encode()) for name, text in components.items()}
                    content = (components['system'] + components['prompt'] + (schemas if model_input.tools else '')).encode()
                    texts = [components['system'], components['prompt']]
                    if model_input.tools:
                        texts.append(schemas)
                    tokens = sum(len(tokenizer.encode(text, disallowed_special=())) for text in texts) if tokenizer else None
                    row = {'instanceId': identifier, 'system': key.split('/')[0], 'category': key.split('/')[1],
                           'strategy': strategy, 'surface': surface, 'familyBytes': family_bytes, **sizes,
                           'toolCount': len(model_input.tools), 'initialContentBytes': len(content),
                           'initialContentSha256': hashlib.sha256(content).hexdigest(),
                           'bytesProvenance': 'measured', 'promptTokens': None,
                           'initialContentTokens': tokens,
                           'tokenProvenance': 'derived' if tokenizer else 'unavailable',
                           'bytesPer4TokensEstimated': math.ceil(len(content) / 4),
                           'estimateProvenance': 'estimated', 'providerFramingTokens': None,
                           'feasibility': 'unknown'}
                    stream.write(json.dumps(row) + '\n')
                    for dimension in ('all', row['system'], row['system'] + '/' + row['category']):
                        groups[(dimension, strategy, surface)].append(row)
                if index % 50 == 0:
                    print(f'Profiled {index}/{len(manifest["instances"])} incidents', flush=True)
        summary = []
        for (group, strategy, surface), records in sorted(groups.items()):
            summary.append({'group': group, 'strategy': strategy, 'surface': surface,
                            **stats([r['initialContentBytes'] for r in records]),
                            'initialContentTokens': stats([r['initialContentTokens'] for r in records]) if tokenizer else None,
                            'bytesPer4TokensEstimated': stats([r['bytesPer4TokensEstimated'] for r in records])})
        (staging / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
        sources = ['src/ctxbench/runtime/runtime.py', 'src/ctxbench/ai/strategies/inline.py',
                   'src/ctxbench/ai/strategies/client_tools.py', 'src/ctxbench/adapters/cloud_opsbench/package.py']
        repo = Path(__file__).resolve().parents[2]
        provenance = {'profileSchemaVersion': 2, 'familyBytesScope': 'canonical UTF-8 text' if canonical else 'native files',
                      'datasetDigest': tree_digest(root), 'profilerSha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                      'sourceHashes': {p: hashlib.sha256((repo / p).read_bytes()).hexdigest() for p in sources},
                      'scope': 'initial generic ModelInput before provider serialization',
                      'tokenizer': {'encoding': encoding, 'version': tokenizer_version} if tokenizer else None,
                      'tokenCountScope': 'sum of encoded system, prompt and generic schema texts',
                      'estimateFormula': 'ceil(initialContentBytes / 4)', 'providerFraming': 'unavailable', 'outputReservation': None,
                      'remoteMcpProfiling': 'unavailable', 'policyInput': False,
                      'datasetVersion': manifest['datasetVersion'], 'upstream': manifest['upstream']}
        (staging / 'provenance.json').write_text(json.dumps(provenance, indent=2) + '\n')
        staging.rename(output)
    print(json.dumps({'output': str(output), 'incidents': len(manifest['instances'])}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--upstream-root', type=Path)
    parser.add_argument('--encoding', help='Explicit tiktoken encoding; first use may download tokenizer data')
    args = parser.parse_args()
    profile(args.dataset_root, args.output, args.upstream_root, args.encoding)
