"""Offline acceptance against an explicitly supplied pinned upstream checkout."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import os
from pathlib import Path
from types import SimpleNamespace

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest

from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
from ctxbench.adapters.cloud_opsbench.mcp_server import create_app
from ctxbench.adapters.cloud_opsbench.package import TASK_ID
from ctxbench.adapters.cloud_opsbench.upstream import load_upstream
from ctxbench.adaptive.runtime_adapter import _runtime_request
from ctxbench.ai.engine import Engine
from ctxbench.ai.models.base import ModelAdapter, ModelResponse, ToolCall
from ctxbench.benchmark.models import TrialSpec
from ctxbench.benchmark.runtime_adapter import TrialRuntimeAdapter
from ctxbench.runtime import ProvisioningRuntime

from tests.test_runtime_instance_scope import ProbeEngine, request


@pytest.fixture(scope="module")
def package():
    upstream = os.environ.get("CLOUD_OPSBENCH_UPSTREAM")
    root = Path(os.environ.get("CLOUD_OPSBENCH_DATASET", "datasets/cloud-opsbench/native-v1"))
    if not upstream or not root.is_dir():
        pytest.skip("Set CLOUD_OPSBENCH_UPSTREAM and prepare the native pilot for integration acceptance")
    return CloudOpsBenchDatasetAdapter(root, upstream_root=upstream)


def samples(namespace):
    return [("GetAlerts", {}), ("GetClusterConfiguration", {}),
            ("GetResources", {"resource_type": "pods", "namespace": namespace}),
            ("GetResources", {"resource_type": "not-a-resource", "namespace": namespace}),
            ("GetResources", {"resource_type": "pods", "namespace": "nonexistent-empty-namespace"}),
            ("GetResources", {}),  # missing required argument
            ("GetResources", {"resource_type": "pods", "namespace": namespace, "ignored": True}),
            ("CheckNodeServiceStatus", {"node_name": "invalid", "service_name": "invalid"}),
            ("NotATool", {})]


def test_local_tools_match_pinned_executor_and_isolate_instances(package):
    tools, core = load_upstream(package._upstream_root)
    ids = package.list_instance_ids()
    assert len(ids) == 2
    services = {identifier: package.tool_provider(instance_id=identifier) for identifier in ids}
    try:
        outputs = {}
        for identifier in [*ids, ids[0]]:
            case = package._case(identifier, TASK_ID)
            system = "boutique" if case.parent.parent.name == "boutique" else "train-ticket"
            registry = tools.build_tool_registry(tools.create_k8s_tools(str(case), system, case.parent.name))
            executor = core.ToolExecutor(registry)
            service = services[identifier]
            assert [spec.name for spec in service.list_tools()] == list(registry)
            for spec in service.list_tools():
                schema = registry[spec.name].args_schema
                assert spec.input_schema == (schema.model_json_schema() if schema else {"type": "object", "properties": {}})
                assert "instance_id" not in spec.input_schema.get("properties", {})
            observations = []
            for name, arguments in samples(system):
                official = executor.execute(name, arguments)
                result = service.call_tool(name, arguments)
                assert result.content == (official["observation"] if official["success"] else official["error"])
                assert result.is_error == (not official["success"])
                if arguments.get("namespace") == "nonexistent-empty-namespace":
                    assert result.content == "No resources found in nonexistent-empty-namespace namespace."
                observations.append(result.content)
            if identifier in outputs:
                assert outputs[identifier] == observations
            outputs[identifier] = observations
        assert outputs[ids[0]] != outputs[ids[1]]

        def investigate(identifier):
            service = package.tool_provider(instance_id=identifier, allowed_operations=["GetAlerts"])
            try:
                assert [spec.name for spec in service.list_tools()] == ["GetAlerts"]
                assert service.call_tool("GetResources", {}).is_error
                return service.call_tool("GetAlerts", {}).content
            finally:
                service.close()
        with ThreadPoolExecutor(max_workers=4) as pool:
            selected = [ids[0], ids[1], ids[0], ids[0]]
            results = list(pool.map(investigate, selected))
        assert results == [outputs[identifier][0] for identifier in selected]
    finally:
        for service in services.values():
            service.close()
    with pytest.raises(KeyError):
        package.tool_provider(instance_id="unknown")
    for allowed in ([], ["GetAlerts", "GetAlerts"], ["unknown"]):
        with pytest.raises(ValueError, match="allowed_operations"):
            package.tool_provider(instance_id=ids[0], allowed_operations=allowed)


def test_one_http_service_supports_interleaved_and_concurrent_mcp_clients(package):
    app = create_app(package)
    ids = package.list_instance_ids()

    async def investigate(client, identifier):
        url = f"http://localhost/incidents/{identifier}/mcp"
        async with streamable_http_client(url, http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                catalog = await session.list_tools()
                local = package.tool_provider(instance_id=identifier)
                try:
                    assert [(tool.name, tool.description, tool.inputSchema) for tool in catalog.tools] == [
                        (spec.name, spec.description, spec.input_schema) for spec in local.list_tools()]
                    observations = []
                    namespace = "boutique" if package._case(identifier, TASK_ID).parent.parent.name == "boutique" else "train-ticket"
                    for name, arguments in samples(namespace):
                        expected = local.call_tool(name, arguments)
                        actual = await session.call_tool(name, arguments)
                        assert actual.isError == expected.is_error
                        assert len(actual.content) == 1
                        assert actual.content[0].text == expected.content
                        observations.append(actual.content[0].text)
                    return observations
                finally:
                    local.close()

    async def run():
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
                reference = {}
                for identifier in [*ids, ids[0]]:
                    observations = await investigate(client, identifier)
                    if identifier in reference:
                        assert reference[identifier] == observations
                    reference[identifier] = observations
                selected = [ids[0], ids[1], ids[0], ids[0]]
                results = await asyncio.gather(*(investigate(client, identifier) for identifier in selected))
                assert results == [reference[identifier] for identifier in selected]
                for method in ("GET", "POST", "DELETE"):
                    response = await client.request(method, "http://localhost/incidents/unknown/mcp")
                    assert response.status_code == 404
                    assert response.text == "Unknown incident"
    async def bounded_run():
        async with asyncio.timeout(15):
            await run()
    asyncio.run(bounded_run())


@pytest.mark.parametrize("workflow", ["benchmark", "adaptive"])
@pytest.mark.parametrize("native", [True, False])
def test_entry_points_route_both_pilot_ids_without_mutating_template(package, workflow, native, monkeypatch):
    params = {"mcp_server": {"server_url": "https://example.com/incidents/{instance_id}/mcp"}}
    original = deepcopy(params)
    captured = []
    monkeypatch.setattr("ctxbench.runtime.runtime.MCPRuntime.from_config", lambda config: captured.append(config))
    for identifier in [*package.list_instance_ids(), package.list_instance_ids()[0]]:
        if workflow == "benchmark":
            trial = TrialSpec.model_validate({"id": "trial", "experimentId": "offline", "taskId": TASK_ID,
                "taskStatement": "diagnose", "instanceId": identifier, "provider": "mock", "params": params,
                "dataset": {"id": "ctxbench/cloud-opsbench", "version": "native-v1"},
                "strategy": "remote_mcp", "representation": "json", "surface": "diagnostics",
                "configurationId": "remote"})
            runtime_request = TrialRuntimeAdapter().to_runtime_request(trial)
        else:
            execution = SimpleNamespace(instance_id=identifier, task_id=TASK_ID, candidate_id="remote")
            runtime_request = _runtime_request({"task": "diagnose", "provider": "mock", "model_name": "mock",
                "configuration": {"strategy": "remote_mcp", "representation": "json", "surface": "diagnostics"},
                "surface_spec": {}, "params": params}, execution, {"candidateId": "remote"})

        def probe(ai_request, factories):
            assert ai_request.params["mcp_server"]["server_url"] == f"https://example.com/incidents/{identifier}/mcp"
            if native:
                from ctxbench.ai.models.openai import OpenAIModel
                from ctxbench.ai.models.claude import ClaudeModel
                from ctxbench.ai.models.gemini import GeminiModel
                expected_url = ai_request.params["mcp_server"]["server_url"]
                assert OpenAIModel()._build_native_mcp_tools(ai_request)[0]["server_url"] == expected_url
                assert ClaudeModel()._build_native_mcp_servers(ai_request)[0]["url"] == expected_url
                gemini = GeminiModel()._build_native_mcp_tool(ai_request)
                payload = gemini.model_dump(mode="json") if hasattr(gemini, "model_dump") else gemini
                assert payload["mcp_servers"][0]["streamable_http_transport"]["url"] == expected_url
            else:
                factories["remote_mcp"]()
                assert captured[-1] == ai_request.params["mcp_server"]
        ProvisioningRuntime(ProbeEngine(probe), package).execute(runtime_request)
        assert params == original


@pytest.mark.parametrize("strategy", ["local_function", "remote_mcp"])
def test_attempt_budgets_traces_and_recovery_are_request_scoped(package, strategy, monkeypatch):
    class ScriptModel(ModelAdapter):
        def generate(self, model_input, ai_request, trace=None):
            if not model_input.previous_tool_calls or ai_request.params.get("exhaust"):
                return ModelResponse(requested_tool_calls=[ToolCall(name="GetAlerts", arguments={})])
            return ModelResponse(text="offline diagnosis")

    ids = package.list_instance_ids()
    # HTTP protocol parity is tested above. Here the remote runtime factory is
    # replaced with the same service to exercise the actual shared tool loop.
    if strategy == "remote_mcp":
        def factory(config):
            identifier = config["server_url"].split("/")[-2]
            return package.tool_provider(instance_id=identifier, allowed_operations=config["allowed_operations"])
        monkeypatch.setattr("ctxbench.runtime.runtime.MCPRuntime.from_config", factory)

    def investigate(item):
        identifier, exhaust = item
        params = {"max_steps": 2, "exhaust": exhaust,
                  "mcp_server": {"server_url": "https://example.com/incidents/{instance_id}/mcp"}}
        engine = Engine()
        engine._models["mock"] = ScriptModel()
        runtime = ProvisioningRuntime(engine, package)
        return runtime.execute(request(strategy, instance_id=identifier, params=params,
                                       operations=["GetAlerts"], task_id=TASK_ID)).ai_result

    selected = [(ids[0], True), (ids[1], False), (ids[0], False), (ids[0], False)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(investigate, selected))
    assert "max_steps=2" in results[0].error
    assert len(results[0].tool_calls) == 2
    for (identifier, _), result in zip(selected[1:], results[1:]):
        assert result.error is None
        assert result.answer == "offline diagnosis"
        assert len(result.tool_calls) == 1
        service = package.tool_provider(instance_id=identifier)
        try:
            assert result.tool_calls[0]["result"] == service.call_tool("GetAlerts", {}).content
        finally:
            service.close()
    assert results[2].tool_calls is not results[3].tool_calls
