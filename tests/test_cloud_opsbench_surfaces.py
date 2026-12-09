"""Independent canonical content checks and surface transport boundaries."""
import asyncio
import json
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ctxbench.adapters.cloud_opsbench.canonical import CanonicalToolService
from ctxbench.adapters.cloud_opsbench.diagnostic import DIAGNOSTIC_OPERATIONS
from ctxbench.adapters.cloud_opsbench.mcp_server import create_app
from ctxbench.ai.runtime import MCPRuntime


def corpus(marker='a'):
    key = json.dumps(['get', 'pods', 'public', '', 'table', False, ''], separators=(',', ':'))
    values = {
        'case.json': {'namespace': 'public'}, 'alerts.json': [marker],
        'kubernetes.json': {key: {'stdout': 'NAME\npod-a', 'evidence': 'captured command'}},
        'probes.json': [{'namespace': 'public', 'service_name': 'api', 'port': 80, 'status': 'failed', 'stdout': 'Connection Failed'}],
        'units.json': [{'node': 'worker-01', 'unit': 'kubelet', 'stdout': marker}],
        'topology.json': {'edges': [{'caller': 'web', 'callee': 'api'}]},
        'manifests.json': [{'kind': 'Deployment', 'namespace': 'public', 'name': 'api', 'path': 'manifests/api.yaml', 'evidence': 'GetAppYAML:{"app_name":"api"}'}],
    }
    return {**{k: json.dumps(v) for k, v in values.items()},
            'manifests/api.yaml': 'kind: Deployment\n', 'code/api/main.py': marker,
            'logs.jsonl': '\n'.join(json.dumps(['api', str(n), f'line-{n}']) for n in range(70)),
            'untimed_logs/api.log': 'untimed\n' * 60}


def call(service, name, args=None):
    result = service.call_tool(name, args or {})
    assert not result.is_error, result.content
    return json.loads(result.content)


def test_independent_content_and_missing_semantics(monkeypatch):
    content = corpus()
    # The service must never open a file, including private cache/oracle paths.
    monkeypatch.setattr(Path, 'open', lambda *a, **k: pytest.fail('filesystem access'))
    service = CanonicalToolService(content)
    assert call(service, 'GetAlerts')['alerts'] == ['a']
    resource = call(service, 'GetResources', {'resource_type': 'po'})
    assert resource['stdout'] == 'NAME\npod-a'
    assert resource['sources'] == ['kubernetes.json']
    assert call(service, 'DescribeResource', {'resource_type': 'pods', 'name': 'missing'})['status'] == 'not_captured'
    assert call(service, 'GetAppYAML', {'app_name': 'api'})['manifests'][0]['text'] == 'kind: Deployment\n'
    assert call(service, 'GetResources', {'resource_type': 'deploy', 'output_yaml': True})['manifests'][0]['text'] == 'kind: Deployment\n'
    logs = call(service, 'GetRecentLogs', {'namespace': 'public', 'service_name': 'api'})['logs'][0]
    assert logs['timestamped'] == [{'timestamp_ns': str(n), 'text': f'line-{n}'} for n in range(20, 70)]
    assert logs['untimed'] == ['untimed'] * 50
    assert call(service, 'CheckServiceConnectivity', {'namespace': 'public', 'service_name': 'api', 'port': 80})['records'][0]['status'] == 'failed'
    assert call(service, 'CheckServiceConnectivity', {'namespace': 'public', 'service_name': 'api', 'port': 81})['status'] == 'not_captured'
    assert call(service, 'CheckNodeServiceStatus', {'node_name': 'worker-01', 'service_name': 'kubelet'})['records'][0]['stdout'] == 'a'
    assert call(service, 'GetServiceDependencies', {'service_name': 'api'})['edges'] == [{'caller': 'web', 'callee': 'api'}]
    assert call(service, 'GetServiceDependencies', {'service_name': 'absent'})['status'] == 'empty'
    assert call(service, 'ListCodeFiles', {'app_name': 'api'})['files'] == ['main.py']
    assert call(service, 'GetSourceCode', {'app_name': 'api', 'file_path': 'main.py'})['text'] == 'a'


@pytest.mark.parametrize('name,args', [
    ('GetAlerts', {'unknown': 1}), ('GetRecentLogs', {'namespace': 'public', 'service_name': 'api', 'lines': 1}),
    ('GetRecentLogs', {'namespace': 'other', 'service_name': 'api'}),
    ('GetResources', {'resource_type': 'pods', 'show_labels': True, 'output_wide': True}),
    ('GetResources', {'resource_type': 'imaginary'}),
    ('CheckServiceConnectivity', {'namespace': 'public', 'service_name': 'api', 'port': True}),
    ('GetSourceCode', {'app_name': 'api', 'file_path': '../secret'}),
    ('GetErrorLogs', {}), ('GetClusterConfiguration', {}),
])
def test_invalid_arguments(name, args):
    assert CanonicalToolService(corpus()).call_tool(name, args).is_error


def test_catalog_and_client_filter(monkeypatch):
    diagnostic = CanonicalToolService(corpus(), DIAGNOSTIC_OPERATIONS)
    assert {s.name for s in diagnostic.list_tools()} == set(DIAGNOSTIC_OPERATIONS)
    assert diagnostic.call_tool('ReadEvidence', {'path': 'alerts.json'}).is_error
    evidence = CanonicalToolService(corpus(), ['ListEvidence', 'ReadEvidence'])
    assert evidence.call_tool('GetAlerts', {}).is_error
    no_code = {k: v for k, v in corpus().items() if not k.startswith('code/')}
    with pytest.raises(ValueError):
        CanonicalToolService(no_code, ['GetSourceCode'])
    client = MCPRuntime(transport='in_memory', server=diagnostic, allowed_operations=['GetAlerts'])
    async def discovered():
        return diagnostic.list_tools()
    monkeypatch.setattr(client, '_list_tools_async', discovered)
    assert [s.name for s in client.list_tools()] == ['GetAlerts']
    with pytest.raises(ValueError, match='not allowed'):
        client.call_tool('ReadEvidence', {'path': 'alerts.json'})


def test_sdk_asgi_surfaces_concurrent_aba():
    class Package:
        _manifest = {'evidenceMode': 'suite-canonical-v1'}
        def _case(self, identifier, task):
            if identifier not in {'a', 'b'}:
                raise KeyError(identifier)
        def tool_provider(self, *, instance_id, allowed_operations=None):
            return CanonicalToolService(corpus(instance_id), allowed_operations)
    package = Package()
    app = create_app(package)
    async def run():
        async with asyncio.timeout(30), app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
                async def inspect(identifier, surface):
                    url = f'http://localhost/incidents/{identifier}/surfaces/{surface}/mcp'
                    async with streamable_http_client(url, http_client=client) as (read, write, _):
                        async with ClientSession(read, write) as session:
                            await session.initialize()
                            names = [s.name for s in (await session.list_tools()).tools]
                            expected_names = list(DIAGNOSTIC_OPERATIONS) if surface.startswith('diagnostic') else ['ListEvidence', 'ReadEvidence']
                            if surface == 'diagnostic-code':
                                expected_names += ['ListCodeFiles', 'GetSourceCode']
                            assert names == expected_names
                            service = package.tool_provider(instance_id=identifier, allowed_operations=expected_names)
                            for name, args in [('GetAlerts', {}), ('ReadEvidence', {'path': 'alerts.json'}),
                                               ('GetResources', {'resource_type': 'pods'}), ('GetAlerts', {'invalid': 1}),
                                               ('DescribeResource', {'resource_type': 'pod', 'name': 'absent'}),
                                               ('GetAppYAML', {'app_name': 'api'}),
                                               ('GetRecentLogs', {'namespace': 'public', 'service_name': 'api'}),
                                               ('CheckServiceConnectivity', {'namespace': 'public', 'service_name': 'api', 'port': 80}),
                                               ('CheckNodeServiceStatus', {'node_name': 'worker', 'service_name': 'kubelet'}),
                                               ('GetServiceDependencies', {'service_name': 'api'}),
                                               ('ListCodeFiles', {'app_name': 'api'}),
                                               ('GetSourceCode', {'app_name': 'api', 'file_path': 'main.py'})]:
                                expected = service.call_tool(name, args)
                                actual = await session.call_tool(name, args)
                                assert actual.content[0].text == expected.content
                                assert actual.isError == expected.is_error
                            if surface == 'diagnostic':
                                assert json.loads((await session.call_tool('GetAlerts', {})).content[0].text)['alerts'] == [identifier]
                for surface in ('diagnostic', 'diagnostic-code', 'evidence'):
                    await asyncio.gather(*(inspect(i, surface) for i in ('a', 'b', 'a')))
    asyncio.run(run())


@pytest.mark.parametrize('transport', ['local', 'remote'])
@pytest.mark.parametrize('surface', ['diagnostic', 'evidence'])
def test_normal_runtime_and_adaptive_plans(tmp_path, monkeypatch, transport, surface):
    from contextlib import asynccontextmanager
    from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
    from ctxbench.ai.engine import Engine
    from ctxbench.ai.models.base import ModelAdapter, ModelResponse, ToolCall
    from ctxbench.api import plan
    root = Path(__file__).resolve().parents[1]
    release = root / 'datasets/cloud-opsbench/suite-canonical-pilot-v1'
    if not release.is_dir():
        pytest.skip('Requires local canonical pilot release')
    package = CloudOpsBenchDatasetAdapter(release)
    app = create_app(package)
    urls = []
    # Replace only the network connection with ASGI; retain the runtime client,
    # discovery/call filters, SDK protocol, URL resolution and server handlers.
    @asynccontextmanager
    async def session(self):
        urls.append(self._server_url)
        connection_app = create_app(package)
        async with connection_app.router.lifespan_context(connection_app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=connection_app)) as client:
                async with streamable_http_client(self._server_url, http_client=client) as (read, write, _):
                    async with ClientSession(read, write) as sdk:
                        await sdk.initialize()
                        yield sdk, {}
    monkeypatch.setattr(MCPRuntime, 'session', session)
    observed = []
    class Model(ModelAdapter):
        supports_tool_calling = True
        context_overflow_markers = ('context token limit',)
        def generate(self, model_input, request, trace=None):
            if request.strategy_name == 'inline':
                raise RuntimeError('Mock context token limit')
            names = {s.name for s in model_input.tools}
            expected = set(DIAGNOSTIC_OPERATIONS) if surface == 'diagnostic' else {'ListEvidence', 'ReadEvidence'}
            assert names == expected
            name = 'GetAlerts' if surface == 'diagnostic' else 'ReadEvidence'
            args = {} if surface == 'diagnostic' else {'path': 'alerts.json'}
            if not model_input.previous_tool_calls:
                return ModelResponse(requested_tool_calls=[ToolCall(name=name, arguments=args)])
            assert not model_input.tool_results[0].is_error
            result = json.loads(model_input.tool_results[0].content)
            identifier = request.metadata['instance_id']
            content = json.loads((release / 'canonical' / f'{identifier}.json').read_text())
            assert (result['alerts'] if surface == 'diagnostic' else json.loads(result['text'])) == json.loads(content['alerts.json'])
            observed.append(identifier)
            return ModelResponse(text='offline diagnosis')
    original = Engine.__init__
    def init(self, *a, **kw):
        original(self, *a, **kw)
        self._models['mock'] = Model()
    monkeypatch.setattr(Engine, '__init__', init)
    suffix = '' if surface == 'diagnostic' else '-evidence'
    definition = json.loads((root / f'tools/cloud_opsbench/examples/canonical-adaptive-{transport}{suffix}.json').read_text())
    definition['dataset']['root'] = str(release)
    run = plan(definition, output=tmp_path / 'adaptive')
    run.execute()
    assert observed, list(run.requests())
    assert len(list(run.responses())) >= 1
    if transport == 'remote':
        assert urls and all(f'/surfaces/{surface}/mcp' in u and '{instance_id}' not in u for u in urls)
    # Benchmark uses the same explicit surfaces and normal planning validation.
    definition = json.loads((root / 'tools/cloud_opsbench/examples/canonical-benchmark.json').read_text())
    definition['dataset']['root'] = str(release)
    benchmark = plan(definition, output=tmp_path / 'benchmark')
    assert len(list(benchmark.trials())) == 6
    definition = json.loads((root / 'tools/cloud_opsbench/examples/canonical-adaptive-local.json').read_text())
    definition['dataset']['root'] = str(release)
    definition['surfaces']['diagnostic']['operations'] = ['GetSourceCode']
    with pytest.raises(ValueError):
        plan(definition, output=tmp_path / 'unavailable')


def test_native_provider_payloads_retain_server_surface_boundary():
    from ctxbench.ai.models.base import AIRequest
    from ctxbench.ai.models.openai import OpenAIModel
    from ctxbench.ai.models.claude import ClaudeModel
    from ctxbench.ai.models.gemini import GeminiModel
    url = 'https://example.test/incidents/opaque/surfaces/diagnostic/mcp'
    request = AIRequest(question='diagnose', context='', provider_name='mock', model_name='mock',
                        strategy_name='remote_mcp', context_representation='json',
                        params={'mcp_server': {'server_url': url, 'allowed_operations': ['GetAlerts']}}, metadata={})
    openai = OpenAIModel()._build_native_mcp_tools(request)[0]
    claude = ClaudeModel()._build_native_mcp_servers(request)[0]
    gemini = GeminiModel()._build_native_mcp_tool(request).model_dump(mode='json')
    assert openai['server_url'] == claude['url'] == url
    assert gemini['mcp_servers'][0]['streamable_http_transport']['url'] == url
    # Current native integrations do not translate allowed_operations. Therefore
    # the named server route, not a hidden model instruction, enforces this surface.
    assert 'allowed_tools' not in openai
    assert 'allowed_tools' not in claude['tool_configuration']


@pytest.mark.parametrize('example', sorted(Path('tools/cloud_opsbench/examples').glob('canonical-*.json')))
def test_installed_cli_canonical_plans(example, tmp_path):
    import os
    import subprocess
    root = Path(__file__).resolve().parents[1]
    if not (root / 'datasets/cloud-opsbench/suite-canonical-pilot-v1').is_dir():
        pytest.skip('Requires local canonical pilot release')
    result = subprocess.run([str(root / '.venv/bin/llmctxbench'), 'plan', str(example), '--output', str(tmp_path / 'plan')],
                            env={**os.environ, 'PYTHONPATH': str(root / 'src')}, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert 'Planned' in result.stdout
