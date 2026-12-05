"""Regression gates for scoped factories and existing dataset planning contracts."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from ctxbench.adapters.registry import get_default_registry
from ctxbench.adaptive.workflow import _check_strategy_capability
from ctxbench.api import plan
from ctxbench.benchmark.models import ExperimentDataset
from ctxbench.core.errors import CapabilityUnavailableError
from ctxbench.core.surfaces import OperationSurface
from ctxbench.dataset.cache import DatasetCache
from ctxbench.dataset.provider import LocalDatasetPackage
from ctxbench.dataset.resolver import DatasetResolver
from ctxbench.dataset.validation import validate_package
from ctxbench.util.fs import load_json


ROOT = Path(__file__).resolve().parents[1]
LATTES = ROOT / "tests/fixtures/lattes_provider_free/dataset"
REPOQA = ROOT / "tests/fixtures/repoqa_tools_dataset"


def test_package_validation_does_not_instantiate_incident_scoped_factory():
    class Scoped(LocalDatasetPackage):
        def tool_provider(self, *, instance_id):
            pytest.fail("package discovery must not choose an incident")

    report = validate_package(Scoped(ExperimentDataset(root=str(LATTES))))
    assert report.conformant
    assert report.optional_capabilities["tool_provider"]
    assert report.contributed_tools is None


def test_package_validation_preserves_legacy_factory_results_and_internal_errors():
    package = LocalDatasetPackage(ExperimentDataset(root=str(LATTES)))
    sentinel = object()
    package.tool_provider = lambda: sentinel
    assert validate_package(package).contributed_tools is sentinel

    def broken():
        raise TypeError("inside legacy adapter")

    package.tool_provider = broken
    with pytest.raises(TypeError, match="inside legacy adapter"):
        validate_package(package)


def test_adaptive_capability_checks_every_selected_incident_and_closes_services():
    calls, closed = [], []

    def factory(*, instance_id, allowed_operations):
        calls.append((instance_id, allowed_operations))
        if instance_id == "invalid":
            raise TypeError("inside scoped adapter")
        return SimpleNamespace(close=lambda: closed.append(instance_id))

    package = SimpleNamespace(tool_provider=factory)
    surface = OperationSurface(operations=["GetAlerts"])
    _check_strategy_capability(package, "tools", "local_function", surface, {}, instance_ids=("A", "B"))
    assert calls == [("A", ["GetAlerts"]), ("B", ["GetAlerts"])]
    assert closed == ["A", "B"]
    with pytest.raises(TypeError, match="inside scoped adapter"):
        _check_strategy_capability(package, "tools", "local_function", surface, {},
                                   instance_ids=("A", "invalid"))
    assert closed == ["A", "B", "A"]
    with pytest.raises(CapabilityUnavailableError, match="incident IDs"):
        _check_strategy_capability(package, "tools", "local_function", surface, {})


@pytest.mark.parametrize("accepts_filter", [True, False])
def test_adaptive_preserves_legacy_factory_signatures(accepts_filter):
    calls, closed = [], []
    service = SimpleNamespace(close=lambda: closed.append(True))
    if accepts_filter:
        def factory(*, allowed_operations=None):
            calls.append(allowed_operations)
            return service
    else:
        def factory():
            calls.append(None)
            return service
    _check_strategy_capability(SimpleNamespace(tool_provider=factory), "old", "local_function",
                               OperationSurface(operations=["read_file"]), {}, instance_ids=("A", "B"))
    assert calls == ([["read_file"]] if accepts_filter else [None])
    assert closed == [True]


@pytest.mark.parametrize("dataset_id,root,operation,representation", [
    ("ctxbench/lattes", LATTES, "get_profile", "json"),
    ("ctxbench/repoqa", REPOQA, "list_files", "code"),
])
def test_existing_datasets_keep_resolution_tasks_surfaces_and_both_planners(
        tmp_path, dataset_id, root, operation, representation):
    ref = ExperimentDataset(id=dataset_id, root=str(root))
    resolved = DatasetResolver().resolve_for_planning(ref, DatasetCache(cache_dir=tmp_path / "cache"))
    assert type(resolved.package) is LocalDatasetPackage
    assert resolved.adapter_ref.root == str(root)
    package = get_default_registry().resolve(resolved.adapter_ref)
    task_id, instance_id = package.list_task_ids()[0], package.list_instance_ids()[0]
    task = package.get_task(task_id)
    context = package.get_context(instance_id, task_id, representation)
    configurations = {
        "inline": {"strategy": "inline", "representation": representation, "surface": "full"},
        "tools": {"strategy": "local_function", "representation": "json", "surface": "ops"},
    }
    surfaces = {"full": {"type": "full_context"}, "ops": {"type": "operations", "operations": [operation]}}
    definition = {
        "kind": "benchmark", "schemaVersion": 3, "id": "old-dataset-regression",
        "dataset": {"id": dataset_id, "root": str(root)},
        "models": {"mock": {"provider": "mock", "name": "mock"}},
        "scope": {"tasks": [task_id], "instances": [instance_id]},
        "configurations": configurations, "surfaces": surfaces,
        "candidates": [["mock", "inline"], ["mock", "tools"]],
        "evaluation": {"enabled": False, "judges": []},
    }
    benchmark = plan(definition, output=tmp_path / "benchmark")
    rows = list(benchmark.trials())
    assert len(rows) == 2
    for row in rows:
        assert row["taskTemplate"] == task.statement
        assert row["taskId"] == task_id and row["instanceId"] == instance_id
        assert row["validationType"] == task.validation_type
        assert row["contextBlocks"] == task.context_blocks
        assert row["dataset"]["id"] == dataset_id
    adaptive = {
        "workflowKind": "adaptive", "schemaVersion": 4, "id": "old-adaptive-regression",
        "dataset": definition["dataset"], "models": definition["models"],
        "configurations": configurations, "surfaces": surfaces,
        "candidates": {name: {"model": "mock", "configuration": name} for name in configurations},
        "workload": {"requests": [{"taskId": task_id, "instanceId": instance_id}]},
        "policy": {"ref": "static", "params": {"candidate": "inline"}},
        "window": {"requests": 1}, "evaluation": {"enabled": False, "judges": []},
    }
    run = plan(adaptive, output=tmp_path / "adaptive")
    saved = load_json(run.root / "adaptive-plan.json")
    assert saved["requests"][0]["taskStatement"] == rows[0]["taskStatement"]
    run.execute()  # mock provider only
    assert list(run.requests())[0]["state"] == "delivered"
    service = package.tool_provider(allowed_operations=[operation])
    try:
        assert [spec.name for spec in service.list_tools()] == [operation]
    finally:
        service.close()
    assert package.get_context(instance_id, task_id, representation) == context
