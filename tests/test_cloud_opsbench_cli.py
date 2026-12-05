"""Offline native-v2 acceptance through installed CLI and adaptive execution.

Like test_cloud_opsbench.py, requires the explicit pinned upstream checkout.
"""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
from ctxbench.adaptive.testing import verify_replay
from ctxbench.ai.engine import Engine
from ctxbench.ai.models.base import ModelAdapter, ModelResponse, ToolCall
from ctxbench.api import open_run, plan
from ctxbench.core.fingerprint import tree_digest
from ctxbench.core.surfaces import OperationSurface
from ctxbench.execution.service import TrialExecutionService
from ctxbench.util.fs import load_json


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "tools/cloud_opsbench/examples"


@pytest.fixture(scope="module")
def native_v2():
    upstream = os.environ.get("CLOUD_OPSBENCH_UPSTREAM")
    root = ROOT / "datasets/cloud-opsbench/native-v2"
    if not upstream or not root.is_dir():
        pytest.skip("Prepare native-v2 and set CLOUD_OPSBENCH_UPSTREAM for CLI acceptance")
    return CloudOpsBenchDatasetAdapter(root, upstream_root=upstream)


def test_native_release_rebuilds_and_retains_native_v1(native_v2, tmp_path):
    old_root = ROOT / "datasets/cloud-opsbench/native-v1"
    before = tree_digest(old_root)
    rebuilt = tmp_path / "rebuilt"
    command = [sys.executable, str(ROOT / "tools/cloud_opsbench/build_native_dataset.py"),
               "--upstream-root", str(native_v2._upstream_root), "--version", "native-v2", "--output", str(rebuilt)]
    rebuilt_digest = None
    frozen_provenance = json.loads((native_v2._root / 'provenance/build.json').read_text())
    for _ in range(2):
        subprocess.run(command, check=True, capture_output=True, text=True)
        current = json.loads((rebuilt / 'provenance/build.json').read_text())
        # The current builder has its own digest. Historical native contents are exact.
        assert current['files'] == frozen_provenance['files']
        current.pop('builderSha256')
        frozen = {k: v for k, v in frozen_provenance.items() if k != 'builderSha256'}
        assert current == frozen
        for relative, expected in frozen['files'].items():
            assert hashlib.sha256((rebuilt / relative).read_bytes()).hexdigest() == expected
        digest_now = tree_digest(rebuilt)
        assert rebuilt_digest is None or digest_now == rebuilt_digest
        rebuilt_digest = digest_now
    old = CloudOpsBenchDatasetAdapter(old_root)
    assert old.list_instance_ids() == native_v2.list_instance_ids()
    for identifier in old.list_instance_ids():
        task_id = old.list_task_ids()[0]
        assert old.get_task(task_id).statement == native_v2.get_task(task_id).statement
        assert old.get_task_instance(identifier, task_id) == native_v2.get_task_instance(identifier, task_id)
        assert old.get_context(identifier, task_id, "json") == native_v2.get_context(identifier, task_id, "json")
    assert old.dataset_instructions() == native_v2.dataset_instructions()
    assert tree_digest(old_root) == before


@pytest.mark.parametrize("example", ["benchmark", "adaptive-local", "adaptive-remote"])
def test_installed_cli_plans_native_examples_without_provider_calls(native_v2, tmp_path, example):
    target = tmp_path / example
    environment = {**os.environ, "PYTHONPATH": str(ROOT / "src"),
                   "CLOUD_OPSBENCH_UPSTREAM": str(native_v2._upstream_root)}
    command = [str(ROOT / ".venv/bin/llmctxbench"), "plan", str(EXAMPLES / f"{example}.json"),
               "--output", str(target)]
    result = subprocess.run(command, check=True, capture_output=True, text=True, env=environment)
    assert "Planned" in result.stdout
    run = open_run(target)
    rows = list(run.trials()) if example == "benchmark" else load_json(target / "adaptive-plan.json")["requests"]
    assert len(rows) == (6 if example == "benchmark" else 4)
    assert {row["instanceId"] for row in rows} == set(native_v2.list_instance_ids())
    for row in rows:
        parameters = native_v2.get_task_instance(row["instanceId"], row["taskId"])["parameters"]
        assert row["taskStatement"] == f"Diagnose the incident in namespace {parameters['namespace']}: {parameters['query']}"
        assert row["validationType"] == "cloud-opsbench-scorer"
        assert row["contextBlocks"] == []
    manifest = load_json(target / "manifest.json")
    assert manifest["dataset"]["id"] == "ctxbench/cloud-opsbench"
    assert manifest["dataset"]["resolvedRevision"] == native_v2._manifest["upstream"]["revision"]
    assert not (target / "responses.jsonl").exists()


def test_surfaces_preserve_incident_catalogs_and_reject_unavailable_operations(native_v2, tmp_path):
    operations = OperationSurface(operations=["GetAlerts", "GetResources"])
    assert native_v2.resolve_surface(operations).operations == ("GetAlerts", "GetResources")
    with pytest.raises(ValueError, match="Unknown Cloud-OpsBench operations"):
        native_v2.resolve_surface(OperationSurface(operations=["invented"]))
    template = load_json(EXAMPLES / "adaptive-local.json")
    template["dataset"]["root"] = str(native_v2._root)
    # Boutique offers source tools; Train-Ticket does not. Package discovery
    # must not turn their union into an executable catalog for every incident.
    template["surfaces"]["diagnostic"]["operations"] = ["GetSourceCode"]
    with pytest.raises(ValueError, match="allowed_operations"):
        plan(template, output=tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()


def test_inline_planning_requires_only_the_native_release(native_v2, tmp_path, monkeypatch):
    monkeypatch.delenv("CLOUD_OPSBENCH_UPSTREAM", raising=False)
    definition = load_json(EXAMPLES / "benchmark.json")
    definition["dataset"]["root"] = str(native_v2._root)
    definition["candidates"] = [["mock", "inline"]]
    run = plan(definition, output=tmp_path / "inline-only")
    assert len(list(run.trials())) == 2
    assert all(row["strategy"] == "inline" for row in run.trials())


@pytest.mark.parametrize("transport", ["local", "remote"])
def test_adaptive_overflow_next_request_recovery_and_resume(native_v2, tmp_path, monkeypatch, transport):
    calls, remote_addresses = [], []

    class OfflineModel(ModelAdapter):
        supports_tool_calling = True
        context_overflow_markers = ("context token limit",)

        def generate(self, model_input, request, trace=None):
            calls.append((request.strategy_name, request.metadata["instance_id"]))
            assert model_input.prompt.startswith(f"# Dataset Instructions\n{native_v2.dataset_instructions()}\n\n")
            if len(calls) == 1:
                assert request.strategy_name == "inline"
                raise RuntimeError("Mock context token limit exceeded")
            if request.strategy_name != "inline" and not model_input.previous_tool_calls:
                assert "GetAlerts" in {tool.name for tool in model_input.tools}
                return ModelResponse(requested_tool_calls=[ToolCall(name="GetAlerts", arguments={})])
            if request.strategy_name != "inline":
                assert model_input.tool_results and not model_input.tool_results[0].is_error
            return ModelResponse(text='{"top_3_predictions": [{"fault_object": "offline", "root_cause": "offline"}]}')

    original_init = Engine.__init__

    def init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        self._models["mock"] = OfflineModel()

    monkeypatch.setattr(Engine, "__init__", init)
    if transport == "remote":
        def remote_factory(config):
            remote_addresses.append(deepcopy(config))
            identifier = config["server_url"].split("/")[-2]
            return native_v2.tool_provider(instance_id=identifier, allowed_operations=config["allowed_operations"])
        monkeypatch.setattr("ctxbench.runtime.runtime.MCPRuntime.from_config", remote_factory)
    definition = load_json(EXAMPLES / f"adaptive-{transport}.json")
    definition["dataset"]["root"] = str(native_v2._root)
    run = plan(definition, output=tmp_path / "run")
    saved = load_json(run.root / "adaptive-plan.json")
    real_execute = TrialExecutionService.execute
    count = 0

    def interrupted(self, request, session, invoke, **kwargs):
        nonlocal count
        count += 1
        if count == 3:
            raise RuntimeError("offline interruption")
        return real_execute(self, request, session, invoke, **kwargs)

    monkeypatch.setattr(TrialExecutionService, "execute", interrupted)
    with pytest.raises(RuntimeError, match="offline interruption"):
        run.execute()
    monkeypatch.setattr(TrialExecutionService, "execute", real_execute)
    assert [row["state"] for row in run.requests()] == ["failed", "delivered", "started", "pending"]
    run.execute()
    records = list(run.requests())
    assert [row["state"] for row in records] == ["failed", "delivered", "delivered", "delivered"]
    assert all(len(row["attempts"]) == 1 for row in records)
    assert [row["attempts"][0]["decision"]["candidateId"] for row in records] == ["inline", "tools", "inline", "inline"]
    assert records[0]["attempts"][0]["observation"]["failureCategory"] == "context_overflow"
    assert len(list(run.responses())) == 3
    assert verify_replay(run.root) == []
    assert load_json(run.root / "adaptive-plan.json") == saved
    before = len(calls)
    run.execute()
    assert len(calls) == before
    if transport == "remote":
        identifier = native_v2.list_instance_ids()[1]
        assert remote_addresses[0]["server_url"].endswith(f"/incidents/{identifier}/mcp")
        assert "{instance_id}" in saved["candidates"][1]["modelParams"]["mcp_server"]["server_url"]
