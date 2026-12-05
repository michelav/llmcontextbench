from __future__ import annotations

from ctxbench.adapters.lattes.package import LattesDatasetAdapter
from ctxbench.adapters.repoqa.package import RepoQADatasetAdapter
from ctxbench.dataset.errors import AdapterUnavailableError
from ctxbench.dataset.registry import AdapterRegistry, ResolvedDatasetRef


def _lattes_factory(ref: ResolvedDatasetRef) -> LattesDatasetAdapter:
    root = ref.materialized_path or ref.root
    if root is None:
        raise AdapterUnavailableError("Lattes adapter requires a materialized dataset root.")
    return LattesDatasetAdapter(root)

def _repoqa_factory(ref: ResolvedDatasetRef) -> RepoQADatasetAdapter:
    root = ref.materialized_path or ref.root
    if root is None:
        raise AdapterUnavailableError("RepoQA adapter requires a materialized dataset root.")
    return RepoQADatasetAdapter(root)


def _cloud_opsbench_factory(ref: ResolvedDatasetRef):
    import os
    from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter

    root = ref.materialized_path or ref.root
    if root is None:
        raise AdapterUnavailableError("Cloud-OpsBench adapter requires a materialized dataset root.")
    return CloudOpsBenchDatasetAdapter(root, upstream_root=os.environ.get("CLOUD_OPSBENCH_UPSTREAM"))


_registry = AdapterRegistry()
_registry.register("ctxbench/lattes", _lattes_factory)
_registry.register("ctxbench/repoqa", _repoqa_factory)
_registry.register("ctxbench/cloud-opsbench", _cloud_opsbench_factory)


def get_default_registry() -> AdapterRegistry:
    return _registry


def get_default_validators() -> dict[str, object]:
    """First-party deterministic validators; third parties need no discovery framework."""
    from ctxbench.adapters.repoqa.evaluation import evaluate_configured_response
    return {"repoqa-scorer": evaluate_configured_response}
