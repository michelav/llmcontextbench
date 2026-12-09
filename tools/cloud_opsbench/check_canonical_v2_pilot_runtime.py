#!/usr/bin/env python3
"""Run prepared mock plans with a scripted tool-capable model; no real providers."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch

from ctxbench.ai.engine import Engine
from ctxbench.ai.models.base import ModelAdapter, ModelResponse, ToolCall
from ctxbench.api import plan, open_run


class ScriptedModel(ModelAdapter):
    supports_tool_calling = True

    def generate(self, model_input, request, trace=None):
        if request.provider_name != 'mock':
            raise ValueError('This verifier permits only mock providers')
        names = {t.name for t in model_input.tools}
        if names and not model_input.previous_tool_calls:
            name = 'GetAlerts' if 'GetAlerts' in names else 'ReadEvidence'
            args = {} if name == 'GetAlerts' else {'path': 'logs.raw.json', 'limit': 1000}
            return ModelResponse(requested_tool_calls=[ToolCall(id='offline-call', name=name, arguments=args)])
        if names and (not model_input.tool_results or any(r.is_error for r in model_input.tool_results)):
            raise ValueError('Scripted tool observation failed')
        if not names and 'logs.raw.json' not in model_input.prompt:
            raise ValueError('Inline did not include raw logs')
        # Deliberately synthetic, not a diagnosis or an oracle-derived answer.
        return ModelResponse(text=json.dumps({'top_3_predictions': [
            {'fault_object': 'offline-fixture', 'root_cause': 'offline-fixture'}]}),
            metadata={'provider': 'mock', 'scripted': True})


def check(root):
    results = []
    original = Engine.__init__

    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self._models['mock'] = ScriptedModel()

    for suffix, destination in [('mock', 'scripted-plan'), ('inline-mock', 'scripted-inline-plan')]:
        definition = json.loads((root / f'experiment-{suffix}.json').read_text())
        if any(m['provider'] != 'mock' for m in definition['models'].values()):
            raise ValueError('Mock-only definition required')
        with patch.object(Engine, '__init__', init):
            print(f'Preparing {destination}', flush=True)
            run = open_run(root / destination) if (root / destination / 'manifest.json').exists() else plan(definition, output=root / destination)
            resolved = json.loads((root / destination / 'resolved.json').read_text())
            if any(m['provider'] != 'mock' for m in resolved['models'].values()):
                raise ValueError('Existing plan must contain only mock providers')
            print(f'Executing {destination}', flush=True)
            run.execute()
            responses = list(run.responses())
            if not responses or any(r['status'] != 'success' for r in responses):
                raise ValueError(f'Scripted runtime failed: {destination}')
            run.execute()
            if list(run.responses()) != responses:
                raise ValueError('Resume changed completed responses')
        results.append({'directory': destination, 'responses': len(responses), 'status': 'passed', 'resumeUnchanged': True})
    report = {'status': 'passed', 'runs': results, 'providerCalls': 0,
              'model': 'scripted offline fixture', 'diagnosticQuality': 'not_evaluated'}
    (root / 'scripted-acceptance.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pilot', type=Path, required=True)
    check(parser.parse_args().pilot.resolve())
