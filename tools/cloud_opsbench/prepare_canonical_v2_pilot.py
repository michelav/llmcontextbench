#!/usr/bin/env python3
"""Prepare a bounded real-provider smoke definition from an offline v2 profile.

Only writes definitions and selection metadata. Never executes a provider.
"""
import argparse
import json
from pathlib import Path

from ctxbench.core.fingerprint import file_digest, tree_digest


def prepare(profile, dataset, output):
    profile, dataset, output = (Path(p).resolve() for p in (profile, dataset, output))
    if output.exists() or output.is_relative_to(dataset):
        raise ValueError('Choose a fresh output outside the release')
    provenance = json.loads((profile / 'provenance.json').read_text())
    if provenance['datasetVersion'] != 'suite-canonical-full-v2':
        raise ValueError('Expected full canonical v2 profile')
    if provenance.get('tokenizer', {}).get('encoding') != 'o200k_base':
        raise ValueError('Expected explicit o200k_base reference counts')
    if provenance['datasetDigest'] != tree_digest(dataset):
        raise ValueError('Profile does not match dataset')
    with (profile / 'initial-inputs.jsonl').open() as stream:
        rows = [json.loads(line) for line in stream]
    inline = [r for r in rows if r['strategy'] == 'inline']
    if len(inline) != 754 or len({r['instanceId'] for r in inline}) != 754:
        raise ValueError('Expected complete population')
    # Admission assumption, not a provider-measured framing count.
    context_limit, output_tokens, margin = 400000, 4096, 16000
    threshold = context_limit - output_tokens - margin
    selected = []
    for system in ('boutique', 'trainticket'):
        eligible = [r for r in inline if r['system'] == system]
        if not eligible:
            raise ValueError(f'Missing system {system}')
        selected.append(min(eligible, key=lambda r: (r['initialContentTokens'], r['instanceId'])))
    source = Path(__file__).parent / 'examples/canonical-v2-benchmark.json'
    definition = json.loads(source.read_text())
    definition.update(id='cloud-opsbench-canonical-v2-readiness-nano', output='runs')
    definition['dataset'] = {'id': 'ctxbench/cloud-opsbench', 'version': provenance['datasetVersion'],
                             'root': str(dataset)}
    definition['models'] = {'answer': {'provider': 'openai', 'name': 'gpt-5.4-nano-2026-03-17',
                                      'modelParams': {'max_output_tokens': output_tokens, 'reasoning': {'effort': 'low'}}}}
    definition['scope']['instances'] = [r['instanceId'] for r in selected]
    definition['configurations']['local-evidence'] = {'strategy': 'local_function', 'representation': 'json', 'surface': 'evidence'}
    definition['candidates'] = [['answer', c] for c in ('local', 'remote', 'local-evidence')]
    definition['execution']['repeats'] = 1
    definition['execution']['options']['max_steps'] = 6
    definition['evaluation'] = {'enabled': True}
    definition['trace'] = {'enabled': True, 'writeFiles': True, 'save_raw_response': True,
                           'save_tool_calls': True, 'save_usage': True, 'save_errors': True}
    inline_ids = [r['instanceId'] for r in selected if r['initialContentTokens'] <= threshold]
    if not inline_ids:
        raise ValueError('No eligible inline incident; do not silently crop')
    output.mkdir(parents=True)
    (output / 'experiment.json').write_text(json.dumps(definition, indent=2) + '\n')
    mock = json.loads(json.dumps(definition))
    mock['id'] += '-mock'
    mock['models']['answer'] = {'provider': 'mock', 'name': 'mock', 'modelParams': {}}
    (output / 'experiment-mock.json').write_text(json.dumps(mock, indent=2) + '\n')
    inline_definition = json.loads(json.dumps(definition))
    inline_definition['id'] += '-inline'
    inline_definition['scope']['instances'] = inline_ids
    inline_definition['candidates'] = [['answer', 'inline']]
    (output / 'experiment-inline.json').write_text(json.dumps(inline_definition, indent=2) + '\n')
    inline_definition['id'] += '-mock'
    inline_definition['models']['answer'] = {'provider': 'mock', 'name': 'mock', 'modelParams': {}}
    (output / 'experiment-inline-mock.json').write_text(json.dumps(inline_definition, indent=2) + '\n')
    calls = 36 + len(inline_ids)
    report = {'profileDigest': file_digest(profile / 'initial-inputs.jsonl'), 'datasetDigest': provenance['datasetDigest'],
              'selection': 'minimum initial inline content tokens per system; ties by opaque ID; no labels used',
              'selected': [{k: r[k] for k in ('instanceId', 'system', 'initialContentTokens')} for r in selected],
              'population': len(inline), 'predictedOverAdmissionBudget': sum(r['initialContentTokens'] > threshold for r in inline),
              'contextWindow': context_limit, 'outputReservation': output_tokens, 'framingMarginAssumed': margin,
              'admissionThreshold': threshold, 'feasibilityProvenance': 'estimated; generic reference encoding, not provider usage',
              'trials': 6 + len(inline_ids), 'inlineInstances': inline_ids, 'maxModelCallsWithoutRetries': calls,
              'costScenarioUSD': (calls * context_limit * .20 + calls * output_tokens * 1.25) / 1e6,
              'costProvenance': 'estimated scenario at full input window each call, uncached, excludes retries/taxes; not an enforced cap',
              'priceSource': 'https://developers.openai.com/api/docs/models/gpt-5.4-nano',
              'priceChecked': '2026-12-08', 'providerCalls': 0,
              'limits': ['Selected smallest cases are not representative of diagnostic difficulty or full population',
                         'Initial prompt fit does not ensure complete tool trajectory fits',
                         'MCP is client-mediated HTTP in the current runtime, not provider-hosted MCP']}
    (output / 'selection.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=Path, required=True)
    parser.add_argument('--dataset-root', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    prepare(args.profile, args.dataset_root, args.output)
