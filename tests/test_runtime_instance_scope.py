from copy import deepcopy
from pathlib import Path

import pytest

from ctxbench.ai.models.base import AIResult
from ctxbench.core.provisioning import ProvisioningConfiguration
from ctxbench.runtime import ProvisioningRuntime, RuntimeRequest


class ProbeEngine:
    def __init__(self, probe):
        self.probe = probe
        self.factories = {}
        self.closed = False

    def copy_with_tool_runtime_factories(self, factories):
        self.factories = factories
        return self

    def execute(self, request):
        self.probe(request, self.factories)
        return AIResult(answer="offline")

    def close(self):
        self.closed = True


def request(strategy, *, instance_id="incident-a", params=None, operations=None, task_id="task"):
    return RuntimeRequest(task="diagnose", task_id=task_id, instance_id=instance_id,
                          provider="mock", model_name="mock",
                          configuration=ProvisioningConfiguration(strategy=strategy, representation="json", surface="test"),
                          surface_spec={"operations": operations} if operations is not None else {},
                          params=params or {})


@pytest.mark.parametrize("alias", ["url", "server_url"])
@pytest.mark.parametrize("native", [True, False])
@pytest.mark.parametrize("endpoint", ["https://example.com/fixed/mcp", "https://example.com/incidents/{instance_id}/mcp"])
def test_remote_scope_is_identical_for_native_and_factory_paths(monkeypatch, alias, native, endpoint):
    configs = []
    monkeypatch.setattr("ctxbench.runtime.runtime.MCPRuntime.from_config", lambda config: configs.append(config))
    params = {"mcp_server": {alias: endpoint, "headers": {"x-test": "unchanged"},
                             "allowed_operations": ["old"]}, "other": "keep"}
    original = deepcopy(params)
    seen = []

    def probe(ai_request, factories):
        if not native:
            factories["remote_mcp"]()
            assert configs[-1] == ai_request.params["mcp_server"]
        seen.append(ai_request.params["mcp_server"])
        assert ai_request.params["other"] == "keep"

    engine = ProbeEngine(probe)
    for identifier in ("incident-a", "incident/b ?#%ç", "incident-a"):
        ProvisioningRuntime(engine, object()).execute(request("remote_mcp", instance_id=identifier,
                                                              params=params, operations=["GetAlerts"]))
    assert params == original
    expected = endpoint.replace("{instance_id}", "incident%2Fb%20%3F%23%25%C3%A7")
    assert seen[1][alias] == expected
    assert all(config["allowed_operations"] == ["GetAlerts"] for config in seen)
    assert seen[0] == seen[2]


@pytest.mark.parametrize("endpoint", ["https://{instance_id}.example.com/mcp", "https://example.com/prefix-{instance_id}/mcp",
                                      "https://example.com/mcp?id={instance_id}", "https://example.com/mcp#{instance_id}"])
def test_invalid_marker_location_rejected_before_engine(endpoint):
    with pytest.raises(ValueError, match="complete URL path segment"):
        ProvisioningRuntime(ProbeEngine(lambda *_: pytest.fail("engine called")), object()).execute(
            request("remote_mcp", params={"mcp_server": {"url": endpoint}}))


@pytest.mark.parametrize("identifier", ["", ".", ".."])
def test_dot_or_empty_segment_rejected(identifier):
    with pytest.raises(ValueError, match="non-dot path segment"):
        ProvisioningRuntime(ProbeEngine(lambda *_: None), object()).execute(
            request("remote_mcp", instance_id=identifier, params={"mcp_server": {"url": "https://example.com/{instance_id}/mcp"}}))


def test_instance_factory_typeerror_propagates_without_retry():
    calls = []

    class Source:
        def tool_provider(self, *, instance_id, allowed_operations):
            calls.append((instance_id, allowed_operations))
            raise TypeError("internal adapter failure")

    with pytest.raises(TypeError, match="internal adapter failure"):
        ProvisioningRuntime(ProbeEngine(lambda *_: None), Source()).execute(
            request("local_function", operations=["GetAlerts"]))
    assert calls == [("incident-a", ["GetAlerts"])]


@pytest.mark.parametrize("dataset", ["lattes", "repoqa"])
@pytest.mark.parametrize("strategy", ["inline", "local_function", "local_mcp"])
def test_existing_datasets_through_runtime(dataset, strategy):
    from ctxbench.adapters.lattes.package import LattesDatasetAdapter
    from ctxbench.adapters.repoqa.package import RepoQADatasetAdapter
    fixtures = Path(__file__).parent / "fixtures"
    if dataset == "lattes":
        package = LattesDatasetAdapter(fixtures / "lattes_provider_free/dataset")
        identifier, task, operation = "1234567890123456", "q_profile", "get_profile"
        arguments = {"lattes_id": identifier}
    else:
        package = RepoQADatasetAdapter(fixtures / "repoqa_tools_dataset")
        identifier, task, operation = "repoqa-workspace-1", package.list_task_ids()[0], "read_file"
        arguments = {"workspace_id": identifier, "path": "src/example.py"}
    direct = package.tool_provider(allowed_operations=[operation])
    expected = direct.call_tool(operation, arguments)
    direct.close()

    def probe(ai_request, factories):
        if strategy == "inline":
            from ctxbench.runtime.runtime import _context_to_text
            assert ai_request.context == _context_to_text(package.get_context(identifier, task, "json").content)
            return
        runtime = factories[strategy]()
        try:
            assert [tool.name for tool in runtime.list_tools()] == [operation]
            result = runtime.call_tool(operation, arguments)
            assert result.content == expected.content
            assert result.is_error == expected.is_error
            if strategy == "local_function":
                with pytest.raises(KeyError):
                    runtime.call_tool("not_selected", arguments)
        finally:
            runtime.close()

    result = ProvisioningRuntime(ProbeEngine(probe), package).execute(
        request(strategy, instance_id=identifier, operations=[operation], task_id=task))
    assert result.ai_result.error is None
