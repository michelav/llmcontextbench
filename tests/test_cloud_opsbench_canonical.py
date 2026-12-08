"""Canonical evidence pagination and transport parity."""
import asyncio
import json

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
from ctxbench.adapters.cloud_opsbench.canonical import CanonicalToolService
from ctxbench.adapters.cloud_opsbench.mcp_server import create_app
from tests.test_cloud_opsbench_package import release
from tests.test_runtime_instance_scope import request
from ctxbench.ai.engine import Engine
from ctxbench.ai.models.base import ModelAdapter, ModelResponse, ToolCall
from ctxbench.runtime import ProvisioningRuntime


def test_complete_pagination_unicode_and_missing_capture():
    service = CanonicalToolService({'a': 'ação\n' * 10000, 'empty': ''})
    chunks, offset = [], 0
    while True:
        result = json.loads(service.call_tool('ReadEvidence', {'path': 'a', 'offset': offset, 'limit': 7}).content)
        chunks.append(result['text'])
        if result['nextOffset'] is None:
            break
        offset = result['nextOffset']
    assert ''.join(chunks) == service.content['a']
    assert json.loads(service.call_tool('ReadEvidence', {'path': 'absent'}).content)['status'] == 'not_captured'
    for args in ({'offset': True}, {'limit': 0}, {'other': 1}):
        assert service.call_tool('ListEvidence', args).is_error
    assert json.loads(service.call_tool('ReadEvidence', {'path': 'empty'}).content)['text'] == ''
    restricted = CanonicalToolService(service.content, ['ReadEvidence'])
    assert restricted.call_tool('ListEvidence', {}).is_error


def test_mcp_uses_identical_canonical_backend():
    # Synthetic package exercises the real HTTP protocol without a local release.
    class Package:
        def _case(self, identifier, task):
            if identifier not in {'a', 'b'}:
                raise KeyError(identifier)
        def tool_provider(self, *, instance_id):
            self._case(instance_id, '')
            return CanonicalToolService({'record': instance_id * 20}, ['ListEvidence', 'ReadEvidence'])
    package = Package()
    app = create_app(package)
    async def run():
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
                async def inspect(identifier):
                    url = f'http://localhost/incidents/{identifier}/mcp'
                    async with streamable_http_client(url, http_client=client) as (read, write, _):
                        async with ClientSession(read, write) as session:
                            await session.initialize()
                            tools = await session.list_tools()
                            assert [t.name for t in tools.tools] == ['ListEvidence', 'ReadEvidence']
                            for name, args in [('ListEvidence', {}), ('ReadEvidence', {'path': 'record', 'limit': 3}),
                                               ('ReadEvidence', {'path': 'absent'}), ('ReadEvidence', {'path': 'record', 'offset': -1})]:
                                expected = package.tool_provider(instance_id=identifier).call_tool(name, args)
                                actual = await session.call_tool(name, args)
                                assert actual.content[0].text == expected.content
                                assert actual.isError == expected.is_error
                await asyncio.gather(inspect('a'), inspect('b'), inspect('a'))
                response = await client.post('http://localhost/incidents/unknown/mcp')
                assert response.status_code == 404
    async def bounded():
        async with asyncio.timeout(20):
            await run()
    asyncio.run(bounded())


def test_normal_runtime_reads_same_canonical_content(release):
    manifest_path = release / 'cloudopsbench.manifest.json'
    manifest = json.loads(manifest_path.read_text())
    manifest['evidenceMode'] = 'suite-canonical-v1'
    manifest_path.write_text(json.dumps(manifest))
    (release / 'canonical').mkdir()
    content = {'record.json': '{"observed": true}'}
    (release / 'canonical/opaque-id.json').write_text(json.dumps(content))
    package = CloudOpsBenchDatasetAdapter(release)
    assert package.get_context('opaque-id', 'diagnose_root_cause').content == content
    assert package.capability_report().optional_capabilities['tool_provider']
    class Model(ModelAdapter):
        def generate(self, model_input, ai_request, trace=None):
            if not model_input.previous_tool_calls:
                return ModelResponse(requested_tool_calls=[ToolCall(name='ReadEvidence', arguments={'path': 'record.json'})])
            return ModelResponse(text='offline diagnosis')
    engine = Engine()
    engine._models['mock'] = Model()
    result = ProvisioningRuntime(engine, package).execute(request(
        'local_function', instance_id='opaque-id', task_id='diagnose_root_cause',
        params={'max_steps': 2}, operations=['ReadEvidence'])).ai_result
    assert result.error is None
    assert json.loads(result.tool_calls[0]['result'])['text'] == content['record.json']

    class InlineModel(ModelAdapter):
        def generate(self, model_input, ai_request, trace=None):
            assert 'record.json' in model_input.prompt
            assert 'observed' in model_input.prompt
            assert 'private-component' not in model_input.prompt
            return ModelResponse(text='inline diagnosis')
    inline_engine = Engine()
    inline_engine._models['mock'] = InlineModel()
    inline_result = ProvisioningRuntime(inline_engine, package).execute(request(
        'inline', instance_id='opaque-id', task_id='diagnose_root_cause')).ai_result
    assert inline_result.error is None
    assert inline_result.answer == 'inline diagnosis'
