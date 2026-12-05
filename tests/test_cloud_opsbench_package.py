"""Small offline fixtures for native task files, discovery and public boundaries."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter
from ctxbench.adapters.cloud_opsbench.package import TASK_ID
from ctxbench.adapters.cloud_opsbench.upstream import REVISION
from ctxbench.adapters.registry import get_default_registry
from ctxbench.api import load_dataset
from ctxbench.benchmark.models import ExperimentDataset
from ctxbench.core.surfaces import FullContextSurface
from ctxbench.dataset.provider import LocalDatasetPackage
from ctxbench.dataset.validation import validate_package


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def release(tmp_path):
    metadata = {"query": "Investigate the alert", "namespace": "public-namespace",
                "result": {"fault_object": "private-component", "root_cause": "cause"}}
    case = tmp_path / "benchmark/boutique/admission/1"
    write_json(case / "metadata.json", metadata)
    write_json(case / "raw_data/nested/events.json", {"records": [1, {"value": None}]})
    write_json(case / "tool_cache.json", {"private": True})
    write_json(tmp_path / "cloudopsbench.manifest.json", {
        "schemaVersion": 2, "datasetVersion": "test-v2", "upstream": {"revision": REVISION},
        "rootCauseVocabulary": ["cause"],
        "instances": [{"instanceId": "opaque-id", "caseKey": "boutique/admission/1"}]})
    write_json(tmp_path / "tasks.json", {
        "datasetId": "ctxbench/cloud-opsbench", "version": "test-v2", "domain": "cloud-operations",
        "tasks": [{"id": TASK_ID, "statement": "Diagnose the incident in namespace {namespace}: {query}",
                   "tags": ["cloud-opsbench", "rca"], "contextBlocks": [],
                   "validation": {"type": "cloud-opsbench-scorer"}}]})
    write_json(tmp_path / "tasks.instance.json", {
        "datasetId": "ctxbench/cloud-opsbench", "version": "test-v2",
        "instances": [{"instanceId": "opaque-id", "tasks": [{"id": TASK_ID, "parameters": {
            "query": metadata["query"], "namespace": metadata["namespace"]}}]}]})
    return tmp_path


def test_conventional_tasks_and_native_evidence_are_independent(release, monkeypatch):
    monkeypatch.delenv("CLOUD_OPSBENCH_UPSTREAM", raising=False)
    ref = ExperimentDataset(root=str(release), id="ctxbench/cloud-opsbench")
    package = get_default_registry().resolve(ref)
    handle = load_dataset(release)
    assert isinstance(handle.package, CloudOpsBenchDatasetAdapter)
    assert handle.instance_ids == ("opaque-id",)
    generic = LocalDatasetPackage(ref)
    assert package.get_task(TASK_ID) == generic.get_task(TASK_ID)
    assert package.get_task_instance("opaque-id", TASK_ID) == generic.get_task_instance("opaque-id", TASK_ID)
    assert package.get_context("opaque-id", TASK_ID, "json").content == {
        "raw_data": {"nested": {"events.json": {"records": [1, {"value": None}]}}}}
    assert not (release / "context").exists()
    assert package.resolve_surface(FullContextSurface()).type == "full_context"
    assert validate_package(package).conformant
    report = package.capability_report()
    assert report.materialized_path == str(release)
    assert report.resolved_revision == REVISION
    assert not report.optional_capabilities["tool_provider"]
    assert not report.optional_capabilities["mcp_server"]


@pytest.mark.parametrize("filename", ["tasks.json", "tasks.instance.json"])
def test_new_release_requires_both_task_files(release, filename):
    (release / filename).unlink()
    with pytest.raises(FileNotFoundError):
        CloudOpsBenchDatasetAdapter(release)


@pytest.mark.parametrize("change", ["query", "namespace", "id", "duplicate", "version", "statement", "validator"])
def test_rejects_task_files_inconsistent_with_native_release(release, change):
    filename = "tasks.json" if change in {"statement", "validator"} else "tasks.instance.json"
    path = release / filename
    data = json.loads(path.read_text())
    if change in {"query", "namespace"}:
        data["instances"][0]["tasks"][0]["parameters"][change] = "incorrect"
    elif change == "id":
        data["instances"][0]["instanceId"] = "unbound"
    elif change == "duplicate":
        data["instances"].append(deepcopy(data["instances"][0]))
    elif change == "version":
        data["version"] = "other-release"
    elif change == "statement":
        data["tasks"][0]["statement"] = "Other task"
    else:
        data["tasks"][0]["validation"]["type"] = "judge"
    write_json(path, data)
    with pytest.raises(ValueError, match="native"):
        CloudOpsBenchDatasetAdapter(release)


def test_historical_manifest_keeps_native_v1_readable(release):
    original = CloudOpsBenchDatasetAdapter(release)
    path = release / "cloudopsbench.manifest.json"
    manifest = json.loads(path.read_text())
    manifest["schemaVersion"] = 1
    write_json(path, manifest)
    (release / "tasks.json").unlink()
    (release / "tasks.instance.json").unlink()
    historical = CloudOpsBenchDatasetAdapter(release)
    assert historical.get_task(TASK_ID) == original.get_task(TASK_ID)
    assert historical.get_task_instance("opaque-id", TASK_ID) == original.get_task_instance("opaque-id", TASK_ID)
    assert historical.dataset_instructions() == original.dataset_instructions()
    assert historical.get_context("opaque-id", TASK_ID, "json") == original.get_context("opaque-id", TASK_ID, "json")
