"""Offline acceptance through the public plan/execute/export lifecycle."""
import csv
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from ctxbench.ai.models.openai import OpenAIModel
from ctxbench.commands.plan import plan_command
from ctxbench.commands.execute import execute_command
from ctxbench.cli import main
from ctxbench.util.artifacts import canonical_trial_identity, canonical_identity_from_trial
from ctxbench.benchmark.models import TrialSpec
from tests.test_provisioning_configurations import experiment_payload, versioned_definition


@pytest.fixture(autouse=True)
def operation_surface(monkeypatch):
    from ctxbench.core.surfaces import ResolvedSurface
    monkeypatch.setattr("ctxbench.dataset.provider.LocalDatasetPackage.resolve_surface", lambda self, surface: ResolvedSurface(surface))


def definition():
    p = experiment_payload()
    p['dataset']['root'] = str(Path(p['dataset']['root']).resolve())
    p['models'] = {'m': {'provider': 'openai', 'name': 'offline'}}
    p['configurations'] = {'remote': {'strategy': 'remote_mcp', 'representation': 'json', 'surface': 'ops', 'mcpOrchestration': 'provider'}}
    p['factors']['configuration'] = ['remote']
    p['execution'] = {'options': {'max_steps': 20, 'mcp_server': {'server_url': 'https://example.invalid/{instance_id}/mcp', 'require_approval': 'never'}}}
    return versioned_definition(p)


@pytest.mark.parametrize('events', [[], [NS(type='mcp_list_tools', error='discovery unavailable')],
    [NS(type='mcp_call', name='find_research_interests', error='temporary'), NS(type='mcp_call', name='find_research_interests', output='evidence')]])
def test_provider_normal_trial_to_responses_create(tmp_path, monkeypatch, events):
    seen = []
    def create(**payload):
        seen.append(payload)
        return NS(output_text='offline final answer', output=events, usage=NS(input_tokens=9, output_tokens=None, total_tokens=None))
    monkeypatch.setattr(OpenAIModel, '_create_client', lambda self: NS(responses=NS(create=create)))
    monkeypatch.setattr('ctxbench.runtime.runtime.MCPRuntime.from_config', lambda *_: pytest.fail('provider created local MCP client'))
    p = tmp_path / 'definition.json'
    p.write_text(json.dumps(definition()))
    out = tmp_path / 'plan'
    plan_command(str(p), str(out), cache_dir=tmp_path / 'cache')
    execute_command(str(out / 'trials.jsonl'))
    trial = json.loads((out / 'trials.jsonl').read_text())
    response = json.loads((out / 'responses.jsonl').read_text())
    assert response['status'] == 'success'
    assert response['response'] == 'offline final answer'
    assert response['mcpOrchestration'] == 'provider'
    assert len(seen) == 1
    tool = seen[0]['tools'][0]
    assert tool['type'] == 'mcp'
    assert tool['server_url'] == f"https://example.invalid/{trial['instanceId']}/mcp"
    assert tool['allowed_tools'] == ['find_research_interests']
    assert trial['taskStatement'] in seen[0]['input']
    assert trial['instanceId'] in seen[0]['input']
    assert seen[0]['instructions']
    assert response['metricsSummary']['steps'] is None
    assert response['metricsSummary']['toolDurationMs'] is None
    assert response['metricsSummary']['inputTokens'] == 9
    assert canonical_identity_from_trial(TrialSpec.model_validate(trial)) == trial['metadata']['canonicalId']
    main(['export', str(out / 'evals.jsonl')])
    row = next(csv.DictReader((out / 'results.csv').open()))
    assert row['mcpOrchestration'] == 'provider'
    assert row['toolDurationMs'] == ''
    execute_command(str(out / 'trials.jsonl'))
    assert len(seen) == 1  # resume


def test_historical_identity():
    args = dict(experiment_id='e', task_id='t', instance_id='i', provider='openai', model_name='m', strategy='remote_mcp', representation='json', repetition=1, configuration_id='remote', surface='ops')
    expected = '{"configuration":{"representation":"json","strategy":"remote_mcp","surface":"ops"},"configurationId":"remote","experimentId":"e","identityVersion":2,"instanceId":"i","modelName":"m","provider":"openai","repeatIndex":1,"taskId":"t"}'
    assert canonical_trial_identity(**args) == expected
    assert canonical_trial_identity(**args, mcp_orchestration='client') == expected
    assert canonical_trial_identity(**args, mcp_orchestration='provider') != expected


def test_two_arms_client_continuation_and_export(tmp_path, monkeypatch):
    from ctxbench.ai.models.base import ToolSpec, ToolResult
    calls, payloads = [], []
    class Runtime:
        def list_tools(self):
            return [ToolSpec(name='find_research_interests', input_schema={'type': 'object'})]
        def call_tool(self, name, arguments):
            calls.append(name)
            return ToolResult(name=name, content='evidence', metadata={'runtime': 'remote_mcp'})
        def close(self):
            pass
    def create(**payload):
        payloads.append(payload)
        if payload['tools'][0]['type'] == 'function' and isinstance(payload['input'], str):
            return NS(output_text='', output=[NS(type='function_call', name='find_research_interests', call_id='c1', arguments='{}')])
        return NS(output_text='answer', output=[])
    monkeypatch.setattr(OpenAIModel, '_create_client', lambda self: NS(responses=NS(create=create)))
    monkeypatch.setattr('ctxbench.runtime.runtime.MCPRuntime.from_config', lambda *_: Runtime())
    d = definition()
    d['configurations']['client'] = {**d['configurations']['remote'], 'mcpOrchestration': 'client'}
    d['candidates'].append(['m', 'client'])
    p = tmp_path / 'definition.json'; p.write_text(json.dumps(d))
    out = tmp_path / 'plan'
    plan_command(str(p), str(out), cache_dir=tmp_path / 'cache')
    execute_command(str(out / 'trials.jsonl'))
    assert calls == ['find_research_interests']
    assert any(isinstance(p['input'], list) and any(i.get('type') == 'function_call_output' for i in p['input']) for p in payloads)
    main(['export', str(out / 'evals.jsonl')])
    rows = list(csv.DictReader((out / 'results.csv').open()))
    assert {r['mcpOrchestration'] for r in rows} == {'client', 'provider'}
    resolved = json.loads((out / 'resolved.json').read_text())
    assert resolved['orchestrationBudgets']['client']['limit'] == 20
    assert resolved['orchestrationBudgets']['remote']['limit'] is None


@pytest.mark.parametrize('strategy', ['local_function', 'local_mcp', 'remote_mcp'])
def test_client_tool_loop_keeps_evidence_from_first_round(tmp_path, monkeypatch, strategy):
    from ctxbench.ai.engine import Engine
    from ctxbench.ai.models.base import AIRequest, ToolResult, ToolSpec

    executed = []
    payloads = []
    calls_by_round = [
        [('first', {'query': 'A'}), ('first-extra', {'query': 'A-extra'})],
        [('second', {'query': 'B'})],
        [],
    ]

    class Runtime:
        def list_tools(self):
            return [ToolSpec(name='lookup', input_schema={'type': 'object'})]

        def call_tool(self, name, arguments):
            executed.append(arguments['query'])
            query = arguments['query']
            return ToolResult(name=name, content=f"evidence-{query}", is_error=query == 'A-extra')

        def close(self):
            pass

    def create(**payload):
        payloads.append(payload)
        requested = calls_by_round[len(payloads) - 1]
        output = [NS(type='reasoning', id='reasoning-first', phase='analysis', summary=['retain rationale'])] if len(payloads) == 1 else []
        output.extend(NS(type='function_call', name='lookup', call_id=f'id-{name}', arguments=json.dumps(arguments))
                      for name, arguments in requested)
        return NS(output_text='answer' if not requested else '', output=output)

    monkeypatch.setattr(OpenAIModel, '_create_client', lambda self: NS(responses=NS(create=create)))
    engine = Engine(tool_runtime_factories={strategy: Runtime})
    request = AIRequest(
        question='Use evidence from both lookups.', context='', provider_name='openai',
        model_name='offline', strategy_name=strategy, context_representation='json',
        params={'max_steps': 3}, metadata={'instance_id': 'fixture'},
    )
    result = engine.execute(request)

    assert result.error is None
    assert executed == ['A', 'A-extra', 'B']
    third_input = payloads[2]['input']
    assert isinstance(third_input, list)
    serialized = json.dumps(third_input)
    assert serialized.count('Use evidence from both lookups.') == 1
    outputs = [item.get('output') for item in third_input if item.get('type') == 'function_call_output']
    assert outputs.count('"evidence-A"') == 1
    assert outputs.count('"evidence-A-extra"') == 1
    assert outputs.count('"evidence-B"') == 1
    assert serialized.count('reasoning-first') == 1
    assert 'analysis' in serialized
    assert serialized.index('id-first') < serialized.index('evidence-A')
    assert serialized.index('id-first-extra') < serialized.index('evidence-A-extra')
    assert serialized.index('evidence-A') < serialized.index('id-second')
    assert serialized.index('id-second') < serialized.index('evidence-B')


def test_openai_retry_reuses_same_input_without_duplicating_history(monkeypatch):
    from ctxbench.ai.engine import Engine
    from ctxbench.ai.models.base import AIRequest, ToolResult, ToolSpec

    payloads = []
    attempts = 0

    class Runtime:
        def list_tools(self):
            return [ToolSpec(name='lookup', input_schema={'type': 'object'})]

        def call_tool(self, name, arguments):
            return ToolResult(name=name, tool_call_id='tool-a', content='evidence-A')

        def close(self):
            pass

    def create(**payload):
        nonlocal attempts
        attempts += 1
        payloads.append(payload)
        if attempts == 1:
            raise TimeoutError('temporary timeout')
        return NS(output_text='answer', output=[])

    monkeypatch.setattr(OpenAIModel, '_create_client', lambda self: NS(responses=NS(create=create)))
    request = AIRequest(
        question='Use evidence', context='', provider_name='openai', model_name='offline',
        strategy_name='local_function', context_representation='json',
        params={'max_steps': 1, 'rate_limit': {'max_attempts': 2, 'base_delay_ms': 0, 'jitter': False}},
        metadata={'instance_id': 'retry-fixture'},
    )
    result = Engine(tool_runtime_factories={'local_function': Runtime}).execute(request)

    assert result.error is None
    assert attempts == 2
    assert payloads[0]['input'] == payloads[1]['input']


@pytest.mark.parametrize('operations,allowed,expected', [([], None, []), (['a','b'], ['b'], ['b']), (None, None, None)])
def test_native_restrictions(operations, allowed, expected):
    from ctxbench.ai.models.base import AIRequest
    request = AIRequest(question='q', context='', provider_name='openai', model_name='offline', strategy_name='remote_mcp', context_representation='json',
        params={'mcp_server': {'url': 'https://example.invalid/mcp', 'allowed_operations': operations, 'allowed_tools': allowed}})
    tool = OpenAIModel()._build_native_mcp_tools(request)[0]
    assert tool.get('allowed_tools') == expected


def test_unsupported_provider_and_approval_never_call_api(monkeypatch):
    from ctxbench.ai.engine import Engine
    from ctxbench.runtime import ProvisioningRuntime, RuntimeRequest
    from ctxbench.core.provisioning import ProvisioningConfiguration
    monkeypatch.setattr(OpenAIModel, '_create_client', lambda *_: pytest.fail('API client created'))
    request = RuntimeRequest(task='q', task_id='t', instance_id='i', provider='gemini', model_name='offline',
        configuration=ProvisioningConfiguration(strategy='remote_mcp', representation='json', surface='ops', mcpOrchestration='provider'),
        surface_spec={}, params={'mcp_server': {'url': 'https://example.invalid/mcp'}})
    assert 'does not support' in ProvisioningRuntime(Engine(), object()).execute(request).ai_result.error
    from ctxbench.ai.models.base import AIRequest
    for approval in ['always', {'always': ['a']}]:
        with pytest.raises(ValueError, match='require_approval'):
            OpenAIModel()._build_native_mcp_tools(AIRequest(question='q', context='', provider_name='openai', model_name='offline', strategy_name='remote_mcp', context_representation='json', params={'mcp_server': {'url': 'https://example.invalid', 'require_approval': approval}}))


def test_adaptive_configuration_roundtrip():
    from ctxbench.adaptive.definition import Configuration
    value = {'strategy': 'remote_mcp', 'representation': 'json', 'surface': 'ops', 'mcpOrchestration': 'provider'}
    assert Configuration.from_definition(value).to_definition() == value


def test_provider_redacts_credentials(monkeypatch):
    from ctxbench.ai.engine import Engine
    from ctxbench.runtime import ProvisioningRuntime, RuntimeRequest
    from ctxbench.core.provisioning import ProvisioningConfiguration
    monkeypatch.setenv('OFFLINE_MCP_TOKEN', 'secret-offline-token')
    def create(**payload):
        assert payload['tools'][0]['authorization'] == 'secret-offline-token'
        return NS(output_text='secret-offline-token', output=[NS(type='mcp_call', error='secret-offline-token')])
    monkeypatch.setattr(OpenAIModel, '_create_client', lambda self: NS(responses=NS(create=create)))
    request = RuntimeRequest(task='q', task_id='t', instance_id='i', provider='openai', model_name='offline',
        configuration=ProvisioningConfiguration(strategy='remote_mcp', representation='json', surface='ops', mcpOrchestration='provider'),
        surface_spec={}, params={'mcp_server': {'url': 'https://example.invalid/mcp', 'auth_token': {'$env': 'OFFLINE_MCP_TOKEN'}}})
    result = ProvisioningRuntime(Engine(), object()).execute(request)
    assert result.ai_result.error is None
    assert 'secret-offline-token' not in json.dumps(result.ai_result.model_dump())


def test_planned_trial_ids_preserve_client_and_distinguish_provider(tmp_path):
    from ctxbench.core.fingerprint import digest
    rows = []
    for index, mode in enumerate([None, 'client', 'provider']):
        d = definition()
        if mode is None:
            d['configurations']['remote'].pop('mcpOrchestration')
        else:
            d['configurations']['remote']['mcpOrchestration'] = mode
        p = tmp_path / f'd{index}.json'; p.write_text(json.dumps(d))
        out = tmp_path / f'p{index}'
        plan_command(str(p), str(out), cache_dir=tmp_path / 'cache')
        rows.append(json.loads((out / 'trials.jsonl').read_text()))
    old = rows[0]
    historical_id = digest([old['experimentId'], old['instanceId'], old['taskId'], old['modelId'], old['configurationId'], old['repeatIndex']])
    assert rows[0]['trialId'] == rows[1]['trialId'] == historical_id
    assert rows[2]['trialId'] != historical_id
