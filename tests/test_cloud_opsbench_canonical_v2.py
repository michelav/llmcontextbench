"""V2 preserves native observation text and leaves the v1 contract intact."""
import asyncio
from contextlib import asynccontextmanager, redirect_stdout
import io
import json
import os
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
from ctxbench.adapters.cloud_opsbench.canonical import CanonicalToolService
from ctxbench.adapters.cloud_opsbench.diagnostic import DIAGNOSTIC_OPERATIONS
from ctxbench.adapters.cloud_opsbench.diagnostic_v2 import OPERATIONS
from ctxbench.adapters.cloud_opsbench.mcp_server import create_app
from ctxbench.adapters.cloud_opsbench.tools import CloudOpsToolService
from ctxbench.ai.models.base import ToolResult
from tools.cloud_opsbench.canonical_v2_content import upgrade_content, require_pilot_report
from tools.cloud_opsbench.verify_canonical_v2 import compare_results

ROOT = Path(__file__).resolve().parents[1]
V2_OPERATIONS = (*DIAGNOSTIC_OPERATIONS, 'GetErrorLogs', 'GetClusterConfiguration')


def public_content(raw=None, errors=None, cluster=None):
    return {path: json.dumps(value, ensure_ascii=False) for path, value in {
        'diagnostic-contract.json': {'version': 2, 'namespace': 'boutique', 'system': 'boutique',
                                    'logServices': ['frontend', 'adservice']},
        'logs.raw.json': raw or {}, 'error-logs.json': errors or {},
        'cluster-configuration.json': cluster or {},
    }.items()}


def test_raw_log_order_repetitions_headers_and_blank_filter(monkeypatch):
    # Timestamps intentionally descend; blanks must be removed BEFORE taking 50.
    records = [f'2026-01-01T00:00:{59-n:02d}Z event-{n}' for n in range(60)]
    records += ['', ' ', 'repeated', 'repeated']
    content = public_content({'frontend': records, 'frontend.previous': 'old\r\n\r\nolder\r\n',
                              'frontend.istio-proxy': ['proxy', '', 'tail']})
    service = CanonicalToolService(content, format_version=2)
    monkeypatch.setattr(Path, 'open', lambda *a, **k: pytest.fail('Runtime filesystem read'))
    actual = service.call_tool('GetRecentLogs', {'namespace': 'boutique', 'service_name': 'frontend'})
    expected = ['From frontend logs:', *records[12:60], 'repeated', 'repeated', '',
                'From previous container logs:', 'old', 'older', '', 'From istio-proxy logs:', 'proxy', 'tail']
    assert not actual.is_error
    assert actual.content == str(expected)


@pytest.mark.parametrize('native,canonical', [('a b', 'b a'), ('a a', 'a'), ('timestampZ', 'timestamp'), ('a\nb', 'a b')])
def test_verifier_rejects_loss_reordering_and_substring_matches(native, canonical):
    with pytest.raises(ValueError, match='observation differs'):
        compare_results(ToolResult(name='x', content=native), ToolResult(name='x', content=canonical), 'fixture')


def test_empty_missing_and_filtering_contracts():
    key = 'GetErrorLogs:{"namespace":"boutique","service_name":"frontend"}'
    for value in ('', None, [], {}, {'total_errors': 0}, {'patterns': []}):
        service = CanonicalToolService(public_content(errors={key: value}), format_version=2)
        assert service.call_tool('GetErrorLogs', {'namespace': 'boutique', 'service_name': 'frontend'}).content == (
            'No error logs found for frontend in boutique namespace.')
    service = CanonicalToolService(public_content(), format_version=2)
    assert service.call_tool('GetErrorLogs', {'namespace': 'boutique', 'service_name': 'frontend'}).content == (
        'Error: Error logs for the specified service are not available.')
    assert service.call_tool('GetRecentLogs', {'namespace': 'boutique', 'service_name': 'frontend'}).content == (
        'No recent logs found for frontend in boutique namespace.')
    assert service.call_tool('GetClusterConfiguration', {}).content == (
        'Error: Cluster configuration snapshot is not available in the dataset.')
    for name, args in [('GetErrorLogs', {}), ('GetRecentLogs', {'namespace': 2}),
                       ('GetRecentLogs', {'namespace': 'boutique', 'service_name': 'frontend', 'lines': 1}),
                       ('GetClusterConfiguration', {'other': 1})]:
        assert service.call_tool(name, args).is_error
    restricted = CanonicalToolService(public_content(), ['GetRecentLogs'], format_version=2)
    assert restricted.call_tool('GetErrorLogs', {}).is_error
    v1 = CanonicalToolService({'case.json': '{"namespace":"boutique"}'})
    assert 'GetClusterConfiguration' not in [s.name for s in v1.list_tools()]
    assert len(V2_OPERATIONS) == len(set(V2_OPERATIONS)) == 10


@pytest.mark.parametrize('cluster', [
    {}, {'GetClusterConfiguration': {'nodes': [], 'node_count': 0}},
    {'GetClusterConfiguration:{}': None, 'GetClusterConfiguration': {'ignored': True}},
    {'GetClusterConfiguration:{}': {}, 'GetClusterConfiguration': {'ignored': True}},
])
@pytest.mark.parametrize('error_value', [None, {'patterns': []}, {'total_errors': 2, 'patterns': ['ação']}, 'recorded text', ['x']])
def test_synthetic_parity_against_real_upstream(tmp_path, cluster, error_value):
    upstream = os.environ.get('CLOUD_OPSBENCH_UPSTREAM')
    if not upstream:
        pytest.skip('Set CLOUD_OPSBENCH_UPSTREAM to the pinned checkout')
    case = tmp_path / 'benchmark/boutique/admission/1'
    (case / 'raw_data').mkdir(parents=True)
    raw = {'frontend.previous': ['old', ' ', 'older'], 'adservice': 'timestampZ line\r\n\r\nlast\n'}
    key = 'GetErrorLogs:{"namespace":"boutique","service_name":"frontend"}'
    cache = {**cluster, key: error_value}
    (case / 'raw_data/logs.json').write_text(json.dumps(raw))
    (case / 'tool_cache.json').write_text(json.dumps(cache))
    native = CloudOpsToolService(case=case, upstream_root=Path(upstream))
    # The public service contract must use the pinned allowed services, including unsupported-query messages.
    from ctxbench.adapters.cloud_opsbench.upstream import load_upstream
    tools, _ = load_upstream(Path(upstream))
    content = public_content(raw, {key: error_value}, cluster)
    contract = json.loads(content['diagnostic-contract.json'])
    contract['logServices'] = sorted(tools.SYSTEM_CONFIG['boutique']['log_services'])
    content['diagnostic-contract.json'] = json.dumps(contract)
    service = CanonicalToolService(content, format_version=2)
    for name in OPERATIONS:
        arguments = [{}] if name == 'GetClusterConfiguration' else [
            {'namespace': 'boutique', 'service_name': s} for s in ('frontend', 'adservice', '__missing__', '')]
        if name != 'GetClusterConfiguration':
            arguments += [{'namespace': ns, 'service_name': 'frontend'} for ns in ('', 'wrong')]
        for args in arguments:
            with redirect_stdout(io.StringIO()):
                expected = native.call_tool(name, args)
            compare_results(expected, service.call_tool(name, args), str((name, args)))
    native.close()


def test_conversion_preserves_raw_bytes_and_only_allowlisted_cache(tmp_path):
    (tmp_path / 'raw_data').mkdir()
    text = '{"frontend": ["2026-01-01Z ação", "", "older"]}\r\n'
    (tmp_path / 'raw_data/logs.json').write_bytes(text.encode())
    (tmp_path / 'tool_cache.json').write_text(json.dumps({'GetClusterConfiguration': {'node_count': 0},
                                                        'GetErrorLogs:{}': [], 'PRIVATE_ORACLE': 'forbidden'}))
    content = {'case.json': '{"namespace":"boutique","logs":{"untimed":{"frontend":"old"}}}',
               'logs.jsonl': 'derived', 'untimed_logs/frontend.log': 'derived', 'other': 'keep'}
    upgraded = upgrade_content(content, tmp_path, {'boutique': {'default_namespace': 'boutique', 'log_services': ['frontend']}})
    assert upgraded['logs.raw.json'].encode() == text.encode()
    assert upgraded['other'] == 'keep'
    assert 'logs.jsonl' not in upgraded and not any(k.startswith('untimed_logs/') for k in upgraded)
    assert 'PRIVATE_ORACLE' not in str(upgraded)
    assert json.loads(upgraded['case.json'])['logs']['path'] == 'logs.raw.json'


def test_full_build_rejects_failed_or_stale_pilot(tmp_path):
    from ctxbench.adapters.cloud_opsbench.upstream import REVISION
    report = tmp_path / 'pilot.json'
    report.write_text(json.dumps({'reportSchema': 2, 'status': 'failed'}))
    with pytest.raises(ValueError, match='incomplete or stale'):
        require_pilot_report(report, REVISION)


@pytest.fixture
def pilot():
    path = ROOT / 'datasets/cloud-opsbench/suite-canonical-pilot-v2'
    if not path.is_dir():
        pytest.skip('Build canonical pilot v2 first')
    return CloudOpsBenchDatasetAdapter(path)


def test_v2_sdk_asgi_concurrent_aba(pilot):
    app = create_app(pilot)
    ids = pilot.list_instance_ids()
    async def run():
        async with asyncio.timeout(40), app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
                async def inspect(identifier):
                    content = pilot.get_context(identifier, 'diagnose_root_cause').content
                    contract = json.loads(content['diagnostic-contract.json'])
                    args = {'namespace': contract['namespace'], 'service_name': contract['logServices'][0]}
                    local = pilot.tool_provider(instance_id=identifier, allowed_operations=V2_OPERATIONS)
                    url = f'http://localhost/incidents/{identifier}/surfaces/diagnostic/mcp'
                    async with streamable_http_client(url, http_client=client) as (read, write, _):
                        async with ClientSession(read, write) as sdk:
                            await sdk.initialize()
                            assert [t.name for t in (await sdk.list_tools()).tools] == list(V2_OPERATIONS)
                            for name, arguments in [(op, {} if op == 'GetClusterConfiguration' else args) for op in OPERATIONS] + [
                                    ('ReadEvidence', {'path': 'logs.raw.json'}), ('GetRecentLogs', {})]:
                                expected = local.call_tool(name, arguments)
                                actual = await sdk.call_tool(name, arguments)
                                assert (actual.isError, actual.content[0].text) == (expected.is_error, expected.content)
                    local.close()
                await asyncio.gather(*(inspect(i) for i in (ids[0], ids[1], ids[0])))
    asyncio.run(run())


@pytest.mark.parametrize('transport', ['local', 'remote'])
def test_v2_normal_adaptive_runtime(pilot, tmp_path, monkeypatch, transport):
    from ctxbench.ai.engine import Engine
    from ctxbench.ai.models.base import ModelAdapter, ModelResponse, ToolCall
    from ctxbench.ai.runtime import MCPRuntime
    from ctxbench.api import plan
    observed = []
    @asynccontextmanager
    async def session(self):
        app = create_app(pilot)
        assert '/surfaces/diagnostic/mcp' in self._server_url
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
                async with streamable_http_client(self._server_url, http_client=client) as (read, write, _):
                    async with ClientSession(read, write) as sdk:
                        await sdk.initialize()
                        yield sdk, {}
    monkeypatch.setattr(MCPRuntime, 'session', session)
    class Model(ModelAdapter):
        supports_tool_calling = True
        context_overflow_markers = ('context token limit',)
        def generate(self, model_input, request, trace=None):
            if request.strategy_name == 'inline':
                assert 'logs.raw.json' in model_input.prompt
                assert 'logs.jsonl' not in model_input.prompt
                raise RuntimeError('Mock context token limit')
            assert {s.name for s in model_input.tools} == set(V2_OPERATIONS)
            if not model_input.previous_tool_calls:
                return ModelResponse(requested_tool_calls=[ToolCall(name='GetClusterConfiguration', arguments={})])
            identifier = request.metadata['instance_id']
            expected = pilot.tool_provider(instance_id=identifier).call_tool('GetClusterConfiguration', {})
            assert model_input.tool_results[0].content == expected.content
            observed.append(identifier)
            return ModelResponse(text='offline diagnosis')
    original = Engine.__init__
    def init(self, *args, **kwargs):
        original(self, *args, **kwargs)
        self._models['mock'] = Model()
    monkeypatch.setattr(Engine, '__init__', init)
    definition = json.loads((ROOT / f'tools/cloud_opsbench/examples/canonical-v2-adaptive-{transport}.json').read_text())
    definition['dataset']['root'] = str(pilot._root)
    run = plan(definition, output=tmp_path / 'adaptive')
    run.execute()
    assert observed
    assert len(list(run.responses())) >= 1
    assert pilot.get_context(pilot.list_instance_ids()[0], 'diagnose_root_cause').metadata['serializationVersion'] == 'suite-canonical-v2'
