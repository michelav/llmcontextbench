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

# Public output taxonomy from the pinned upstream runtime/contracts.py. Keep target
# requirements beside each root-cause label so the response contract is explicit.
_ROOT_CAUSE_GUIDANCE = """
- namespace_cpu_quota_exceeded (Requires Target: NAMESPACE): CPU resource quota exceeded
- namespace_memory_quota_exceeded (Requires Target: NAMESPACE): memory resource quota exceeded
- namespace_pod_quota_exceeded (Requires Target: NAMESPACE): Pod count quota exceeded
- namespace_service_quota_exceeded (Requires Target: NAMESPACE): Service count quota exceeded
- namespace_storage_quota_exceeded (Requires Target: NAMESPACE): storage resource quota exceeded
- missing_service_account (Requires Target: APP): missing ServiceAccount
- node_cordon_mismatch (Requires Target: APP): Pod cannot be scheduled because the node is cordoned
- node_affinity_mismatch (Requires Target: APP): node affinity configuration mismatch
- node_selector_mismatch (Requires Target: APP): node selector mismatch
- pod_anti_affinity_conflict (Requires Target: APP): Pod anti-affinity rule conflict
- taint_toleration_mismatch (Requires Target: APP): taint and toleration mismatch
- cpu_capacity_mismatch (Requires Target: APP): insufficient node CPU capacity
- memory_capacity_mismatch (Requires Target: APP): insufficient node memory capacity
- node_network_delay (Requires Target: NODE): excessive node network latency
- node_network_packet_loss (Requires Target: NODE): node network packet loss
- containerd_unavailable (Requires Target: NODE): containerd unavailable
- kubelet_unavailable (Requires Target: NODE): kubelet unavailable
- kube_proxy_unavailable (Requires Target: NODE): kube-proxy unavailable
- kube_scheduler_unavailable (Requires Target: NODE): kube-scheduler unavailable
- image_registry_dns_failure (Requires Target: APP): image registry DNS resolution failure
- incorrect_image_reference (Requires Target: APP): incorrect image reference
- missing_image_pull_secret (Requires Target: APP): missing image pull secret
- pvc_selector_mismatch (Requires Target: APP): PVC selector mismatch
- pvc_storage_class_mismatch (Requires Target: APP): PVC storage class mismatch
- pvc_access_mode_mismatch (Requires Target: APP): PVC access mode mismatch
- pvc_capacity_mismatch (Requires Target: APP): PVC capacity mismatch
- pv_binding_occupied (Requires Target: APP): PV binding already occupied
- volume_mount_permission_denied (Requires Target: APP): volume mount permission denied
- container_memory_limit_too_low (Requires Target: APP): process killed due to low memory configuration
- liveness_probe_incorrect_protocol (Requires Target: APP): incorrect liveness probe protocol
- liveness_probe_incorrect_port (Requires Target: APP): incorrect liveness probe port
- liveness_probe_incorrect_timing (Requires Target: APP): incorrect liveness probe timing configuration
- readiness_probe_incorrect_protocol (Requires Target: APP): incorrect readiness probe protocol
- readiness_probe_incorrect_port (Requires Target: APP): incorrect readiness probe port
- service_selector_mismatch (Requires Target: APP): Service selector mismatch
- service_port_mapping_mismatch (Requires Target: APP): incorrect Service port mapping
- service_protocol_mismatch (Requires Target: APP): incorrect Service protocol configuration
- service_env_var_address_mismatch (Requires Target: APP): incorrect service address environment variable configuration
- pod_cpu_overload (Requires Target: APP): excessive Pod CPU load
- pod_network_delay (Requires Target: APP): excessive Pod network latency
- service_sidecar_port_conflict (Requires Target: APP): sidecar port conflict
- service_dns_resolution_failure (Requires Target: APP): service DNS resolution failure
- mysql_invalid_credentials (Requires Target: APP): invalid MySQL credentials
- mysql_invalid_port (Requires Target: APP): incorrect MySQL port
- missing_secret_binding (Requires Target: APP): missing Secret binding
- db_connection_exhaustion (Requires Target: APP): database connections exhausted
- db_readonly_mode (Requires Target: APP): database in read-only mode
- gateway_misrouted (Requires Target: APP): incorrect gateway routing
- deployment_zero_replicas (Requires Target: APP): Deployment replica count is 0
- code_busy_loop (Requires Target: APP): application code contains a CPU-intensive busy loop
- code_memory_leak (Requires Target: APP): application code leaks memory or retains data unexpectedly
- code_artificial_delay (Requires Target: APP): application code introduces artificial latency or blocking delay
- code_excessive_file_reads (Requires Target: APP): application code performs excessive file reads
- code_excessive_file_writes (Requires Target: APP): application code performs excessive file writes
- code_wrong_return (Requires Target: APP): application code returns an incorrect value or wrong response
- code_missing_parameter (Requires Target: APP): application code omits a required parameter in a call/request
- code_wrong_argument_order (Requires Target: APP): application code passes arguments in the wrong order
""".strip()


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
        vocabulary = set(self._manifest["rootCauseVocabulary"])
        guidance_labels = {line.split(" ", 2)[1] for line in _ROOT_CAUSE_GUIDANCE.splitlines()}
        if vocabulary != guidance_labels:
            raise ValueError("Canonical root-cause vocabulary differs from the upstream output contract")
        instructions = (
            "Investigate the incident using evidence from this task. Your primary diagnosis must "
            "identify both the most likely root cause and its victim object. The victim object's "
            "kind must match the Requires Target category for the selected root cause. Use one of "
            "these exact fault_object formats: APP -> app/<application-service-name>; "
            "NODE -> node/<node-name>; NAMESPACE -> namespace/<namespace-name>. For APP names, "
            "use the exact service NAME observed in the evidence; when using tools and the name is "
            "unknown, call GetResources(resource_type=\"services\", namespace=...) and use its "
            "NAME column. For NODE names, use an observed node name. Use the namespace from the "
            "incident statement for a NAMESPACE target. Do not use a Pod name as an APP fault_object.\n\n"
            "Choose root_cause exactly from this vocabulary and honor its required target:\n"
            f"{_ROOT_CAUSE_GUIDANCE}\n\n"
            "Return exactly three predictions in descending confidence order. Rank 1 is the "
            "primary diagnosis and is the only prediction scored for correctness; its fault_object "
            "and root_cause must both match the expected labels. Rank 2 and Rank 3 are plausible "
            "alternatives based on evidence already collected; do not make extra tool calls only "
            "to improve those alternatives. Once Rank 1 is supported by sufficient evidence, stop "
            "investigating and return the final answer. Do not infer unavailable evidence.\n\n"
            "Return one strict JSON object in this format:\n"
            '{"key_evidence_summary":"<concise evidence for Rank 1>",'
            '"top_3_predictions":['
            '{"rank":1,"fault_object":"<APP|NODE|NAMESPACE>/<name>","root_cause":"<exact label>"},'
            '{"rank":2,"fault_object":"<APP|NODE|NAMESPACE>/<name>","root_cause":"<exact label>"},'
            '{"rank":3,"fault_object":"<APP|NODE|NAMESPACE>/<name>","root_cause":"<exact label>"}]}')
        if self._manifest.get("evidenceMode") in {"suite-canonical-v1", "suite-canonical-v2"}:
            instructions += (" Evidence is a public incident snapshot. An unavailable or uncaptured "
                             "observation is not proof that a condition is absent. Base conclusions on "
                             "observations returned for this incident; do not assume access to a live cluster.")
        if self._manifest.get("evidenceMode") == "suite-canonical-v2":
            instructions += (" Use the available functions to inspect evidence when they are provided. "
                             "Read each function's description and argument schema; use exact resource and "
                             "service names from observed evidence, correct invalid arguments using tool "
                             "feedback, and stop investigating when evidence supports a concise diagnosis. "
                             "Return the required JSON directly, without commentary outside it.")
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
