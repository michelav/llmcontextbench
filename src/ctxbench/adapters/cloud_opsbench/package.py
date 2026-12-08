from __future__ import annotations

import json
import hashlib
from pathlib import Path

from ctxbench.benchmark.models import ExperimentDataset
from ctxbench.benchmark.surfaces import ResolvedSurface, SurfaceSpec
from ctxbench.dataset.errors import UnsupportedRepresentationError
from ctxbench.dataset.payloads import ContextPayload, EvidencePayload
from ctxbench.dataset.provider import LocalDatasetPackage
from ctxbench.dataset.tasks import TaskDataset, TaskInstanceDataset
from ctxbench.dataset.validation import validate_package

TASK_ID = "diagnose_root_cause"


class CloudOpsBenchDatasetAdapter(LocalDatasetPackage):
    """Read native snapshots using private, release-scoped instance bindings."""

    def __init__(self, dataset_root: str | Path, *, upstream_root: str | Path | None = None) -> None:
        self._root = Path(dataset_root).resolve()
        self._upstream_root = Path(upstream_root).resolve() if upstream_root is not None else None
        self._manifest = json.loads((self._root / "cloudopsbench.manifest.json").read_text())
        if self._manifest.get("schemaVersion") not in {1, 2}:
            raise ValueError("Unsupported Cloud-OpsBench manifest schema")
        self.dataset_paths = ExperimentDataset(
            root=str(self._root), id="ctxbench/cloud-opsbench", version=self._manifest["datasetVersion"]
        )
        if self._manifest.get("evidenceMode") not in (None, "suite-canonical-v1", "suite-canonical-v2"):
            raise ValueError("Unsupported Cloud-OpsBench evidence mode")
        self._cases: dict[str, Path] = {}
        rows = []
        vocabulary = self._manifest["rootCauseVocabulary"]
        if not vocabulary or vocabulary != sorted(set(vocabulary)):
            raise ValueError("Canonical vocabulary must be nonempty, sorted and unique")
        for item in self._manifest["instances"]:
            identifier = item["instanceId"]
            if identifier in self._cases:
                raise ValueError("Duplicate incident identifier")
            case = self._native_path("benchmark", item["caseKey"])
            metadata = json.loads((case / "metadata.json").read_text())
            if metadata["result"]["root_cause"] not in vocabulary:
                raise ValueError("Incident cause missing from release vocabulary")
            self._cases[identifier] = case
            rows.append({"instanceId": identifier, "tasks": [{"id": TASK_ID, "parameters": {
                "query": metadata["query"], "namespace": metadata["namespace"]}}]})
        legacy_tasks = TaskDataset.model_validate({
            "datasetId": "ctxbench/cloud-opsbench", "version": self._manifest["datasetVersion"],
            "domain": "cloud-operations", "tasks": [{"id": TASK_ID,
                "statement": "Diagnose the incident in namespace {namespace}: {query}",
                "tags": ["cloud-opsbench", "rca"], "contextBlocks": [],
                "validation": {"type": "cloud-opsbench-scorer"}}]})
        if self._manifest["schemaVersion"] == 1:
            # Historical native-v1 releases had no task files. Keep them readable
            # for reproduction; new releases always use the conventional loader.
            self._tasks = legacy_tasks
            self._task_instances = TaskInstanceDataset.model_validate({"instances": rows})
        else:
            super().__init__(self.dataset_paths)
            task_file = self._root / "tasks.instance.json"
            if not task_file.is_file():
                raise FileNotFoundError(f"Missing task bindings: {task_file}")
            if self._tasks != legacy_tasks:
                raise ValueError("Cloud-OpsBench tasks differ from the native task contract")
            expected = TaskInstanceDataset.model_validate({
                "datasetId": self.identity(), "version": self._manifest["datasetVersion"], "instances": rows})
            if self._task_instances != expected:
                raise ValueError("Cloud-OpsBench task bindings differ from native metadata")

    def _native_path(self, directory: str, case_key: str) -> Path:
        parts = case_key.split("/")
        if len(parts) != 3 or any(part in {"", ".", ".."} for part in parts):
            raise ValueError("Invalid native case key")
        path = self._root / directory / case_key
        resolved = path.resolve()
        if not resolved.is_relative_to(self._root):
            raise ValueError("Snapshot path escapes release root")
        return resolved

    def _case(self, instance_id: str, task_id: str) -> Path:
        if task_id != TASK_ID:
            raise KeyError(task_id)
        return self._cases[instance_id]

    def get_context(self, instance_id: str, task_id: str,
                    representation: str | None = "json") -> ContextPayload:
        if representation not in {"json", "native_json"}:
            raise UnsupportedRepresentationError(f"Unsupported Cloud-OpsBench representation: {representation}")
        case = self._case(instance_id, task_id)
        if self._manifest.get("evidenceMode") in {"suite-canonical-v1", "suite-canonical-v2"}:
            from .canonical import load_content
            return ContextPayload(role="context", representation=representation,
                                  content=load_content(self._root, instance_id), content_type="application/json",
                                  metadata={"serializationVersion": self._manifest["evidenceMode"]})
        content: dict[str, object] = {}
        if not (case / "raw_data").is_dir():
            raise FileNotFoundError("Missing native raw_data directory")
        for family in ("raw_data", "code"):
            directory = case / family
            if not directory.exists():
                continue
            if directory.is_symlink():
                raise ValueError("Public evidence symlinks are unsupported")
            tree: dict[str, object] = {}
            for path in sorted(directory.rglob("*")):
                if path.is_symlink():
                    raise ValueError("Public evidence symlinks are unsupported")
                if not path.is_file():
                    continue
                relative = path.relative_to(directory)
                node = tree
                for part in relative.parts[:-1]:
                    node = node.setdefault(part, {})
                text = path.read_bytes().decode("utf-8")
                node[relative.name] = json.loads(text) if family == "raw_data" and path.suffix == ".json" else text
            content[family] = tree
        return ContextPayload(role="context", representation=representation, content=content,
                              content_type="application/json",
                              metadata={"serializationVersion": "native-json-v1"})

    def get_oracle(self, instance_id: str, task_id: str) -> object:
        case = self._case(instance_id, task_id)
        return json.loads((case / "metadata.json").read_text())["result"]

    def get_evidence(self, instance_id: str, task_id: str) -> EvidencePayload:
        task = self.get_task(task_id)
        return EvidencePayload(role="evidence", task=task.statement,
                               evidence=self.get_context(instance_id, task_id, "json").content,
                               task_instance=self.get_task_instance(instance_id, task_id))

    def dataset_instructions(self) -> str:
        instructions = ("Diagnose the faulty component and root cause using the available evidence. "
                "Return JSON with top_3_predictions ordered by confidence. Each prediction must contain "
                "fault_object and root_cause. Use a canonical root_cause label exactly as listed. "
                "Only the first prediction is scored. Canonical root_cause vocabulary: "
                + json.dumps(self._manifest["rootCauseVocabulary"], ensure_ascii=False))
        if self._manifest.get("evidenceMode") in {"suite-canonical-v1", "suite-canonical-v2"}:
            instructions += (" Evidence consists of text files addressed by relative paths. "
                             "Missing paths indicate unavailable capture. Use recorded observations "
                             "as evidence of failures. The evidence surface can retrieve every file completely by pagination. Paginated access can retrieve every file completely.")
        if self._manifest.get("evidenceMode") == "suite-canonical-v2":
            instructions += (" Recent logs retain snapshot order and original timestamps. "
                             "GetRecentLogs, GetErrorLogs and GetClusterConfiguration return native observation text.")
        return instructions

    def tool_provider(self, *, instance_id: str, allowed_operations=None):
        from .tools import CloudOpsToolService
        from .upstream import REVISION

        case = self._case(instance_id, TASK_ID)
        if self._manifest.get("evidenceMode") in {"suite-canonical-v1", "suite-canonical-v2"}:
            from .canonical import CanonicalToolService, load_content
            return CanonicalToolService(load_content(self._root, instance_id), allowed_operations,
                                        format_version=2 if self._manifest["evidenceMode"] == "suite-canonical-v2" else 1)
        if self._upstream_root is None:
            raise ValueError("Cloud-OpsBench tools require an explicit pinned upstream_root")
        if self._manifest["upstream"]["revision"] != REVISION:
            raise ValueError("Dataset and tool implementation revisions differ")
        return CloudOpsToolService(case=case, upstream_root=self._upstream_root,
                                   allowed_operations=allowed_operations)

    def resolve_surface(self, surface: SurfaceSpec) -> ResolvedSurface:
        if surface.type == "full_context":
            return ResolvedSurface(surface)
        # Validate against the pinned catalogs without merging their schemas or
        # exposing one incident's tools in another incident's investigation.
        known = set()
        for instance_id in self.list_instance_ids():
            service = self.tool_provider(instance_id=instance_id)
            try:
                known.update(spec.name for spec in service.list_tools())
            finally:
                service.close()
        unknown = set(surface.operations) - known
        if unknown:
            raise ValueError(f"Unknown Cloud-OpsBench operations: {', '.join(sorted(unknown))}")
        return ResolvedSurface(surface, tuple(surface.operations))

    def capability_report(self):
        report = validate_package(self)
        report.materialized_path = str(self._root)
        report.resolved_revision = self._manifest["upstream"]["revision"]
        provenance = self._root / "provenance/build.json"
        if provenance.is_file():
            report.content_hash = "sha256:" + hashlib.sha256(provenance.read_bytes()).hexdigest()
        report.optional_capabilities["tool_provider"] = (self._upstream_root is not None or
            self._manifest.get("evidenceMode") in {"suite-canonical-v1", "suite-canonical-v2"})
        report.optional_capabilities["mcp_server"] = False
        return report

    def request_features(self, instance_id: str, task_id: str) -> dict[str, object]:
        self._case(instance_id, task_id)
        return {"context_bytes": None, "validation_type": "cloud-opsbench-scorer", "task_tag_count": 2}
