#!/usr/bin/env python3
"""Exercise the public framework API offline and retain inspectable run artifacts."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, redirect_stdout
import json
import os
from pathlib import Path
import sys

from ctxbench.api import load_dataset, plan


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


@contextmanager
def upstream_environment(upstream_root: Path | None):
    previous = os.environ.get("CLOUD_OPSBENCH_UPSTREAM")
    if upstream_root is not None:
        os.environ["CLOUD_OPSBENCH_UPSTREAM"] = str(upstream_root.resolve())
    try:
        yield
    finally:
        if previous is None:
            os.environ.pop("CLOUD_OPSBENCH_UPSTREAM", None)
        else:
            os.environ["CLOUD_OPSBENCH_UPSTREAM"] = previous


def definition(name: str, dataset: dict) -> dict:
    value = json.loads((HERE / "examples" / f"{name}.json").read_text())
    value["dataset"] = dataset
    # Execution is deliberately limited to the built-in offline mock. Keep this
    # guard if example definitions are later changed to demonstrate real models.
    if any(model["provider"] != "mock" for model in value["models"].values()):
        raise ValueError("Framework smoke checks require exclusively mock providers")
    if value["evaluation"]["enabled"]:
        raise ValueError("Framework smoke checks require evaluation to be disabled")
    return value


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def check(dataset_root: Path, output: Path, upstream_root: Path | None = None) -> dict:
    dataset_root = dataset_root.resolve()
    output = output.resolve()
    require(not output.exists(), f"Use a fresh output directory: {output}")
    require(not output.is_relative_to(dataset_root), "Output must be outside the dataset release")
    with upstream_environment(upstream_root):
        handle = load_dataset({"id": "ctxbench/cloud-opsbench", "root": str(dataset_root.resolve())})
        package = handle.package
        require(handle.task_ids == ("diagnose_root_cause",), "Unexpected Cloud-OpsBench task catalog")
        require(bool(handle.instance_ids), "The release has no incidents")
        dataset = {"id": package.identity(), "version": package.version(), "root": str(dataset_root.resolve())}

        benchmark = definition("benchmark", dataset)
        benchmark["scope"] = {"tasks": list(handle.task_ids), "instances": list(handle.instance_ids)}
        benchmark["candidates"] = [["mock", "inline"]]
        benchmark["configurations"] = {"inline": benchmark["configurations"]["inline"]}
        benchmark["surfaces"] = {"full": benchmark["surfaces"]["full"]}
        benchmark["execution"] = {"options": {}}
        inline = plan(benchmark, output=output / "inline")
        before = dict(inline.status().counts)
        require(len(list(inline.trials())) == len(handle.instance_ids), "Unexpected inline trial count")
        inline.execute()
        responses = list(inline.responses())
        require(len(responses) == len(handle.instance_ids), "Missing inline mock responses")
        require(all(row["status"] == "success" for row in responses), "Inline mock execution failed")
        inline.execute()
        require(list(inline.responses()) == responses, "Reexecution changed completed inline responses")

        adaptive = definition("adaptive-local", dataset)
        adaptive["candidates"] = {"inline": adaptive["candidates"]["inline"]}
        adaptive["configurations"] = {"inline": adaptive["configurations"]["inline"]}
        adaptive["surfaces"] = {"full": adaptive["surfaces"]["full"]}
        adaptive["policy"] = {"ref": "static", "params": {"candidate": "inline"}}
        adaptive["models"]["mock"]["modelParams"] = {}
        adaptive["execution"] = {"options": {}}
        requests = [{"requestId": f"r-{index + 1}", "taskId": handle.task_ids[0],
                     "instanceId": handle.instance_ids[index % len(handle.instance_ids)]}
                    for index in range(4)]
        adaptive["workload"] = {"requests": requests}
        adaptive_run = plan(adaptive, output=output / "adaptive-inline")
        adaptive_run.execute()
        records = list(adaptive_run.requests())
        require(len(records) == 4 and all(row["state"] == "delivered" for row in records),
                "Adaptive inline mock execution failed")
        require(all(len(row["attempts"]) == 1 for row in records), "Unexpected adaptive attempt count")
        adaptive_run.execute()
        require(list(adaptive_run.requests()) == records, "Reexecution changed completed adaptive requests")

        report = {
            "status": "passed", "provider": "mock", "diagnosticQuality": "not_evaluated",
            "dataset": {"id": package.identity(), "version": package.version(), "instances": len(handle.instance_ids)},
            "inline": {"plannedStatus": before, "status": dict(inline.status().counts),
                       "responses": len(responses), "reexecutionUnchanged": True},
            "adaptiveInline": {"status": dict(adaptive_run.status().counts), "requests": len(records),
                               "reexecutionUnchanged": True},
            "toolChecks": {"status": "not_run", "reason": "Supply a pinned upstream checkout"},
            "remoteProtocol": "not_tested", "scorer": "not_registered",
        }
        if upstream_root is not None:
            catalogs = []
            for identifier in handle.instance_ids:
                service = package.tool_provider(instance_id=identifier, allowed_operations=["GetAlerts"])
                try:
                    require([spec.name for spec in service.list_tools()] == ["GetAlerts"], "Operation filter mismatch")
                    # Upstream handlers may log to stdout; keep our stdout a
                    # single JSON report without changing their implementation.
                    with redirect_stdout(sys.stderr):
                        observation = service.call_tool("GetAlerts", {})
                    require(not observation.is_error, "GetAlerts failed")
                    catalogs.append({"instanceId": identifier, "operation": "GetAlerts", "success": True})
                finally:
                    service.close()
            planned = {}
            for name in ("benchmark", "adaptive-local", "adaptive-remote"):
                value = definition(name, dataset)
                if name == "benchmark":
                    value["scope"] = benchmark["scope"]
                else:
                    value["workload"] = {"requests": requests}
                run = plan(value, output=output / f"planned-{name}")
                planned[name] = dict(run.status().counts)
            report["toolChecks"] = {"status": "passed", "calls": catalogs, "plannedStatus": planned}
        (output / "smoke-report.json").write_text(json.dumps(report, indent=2) + "\n")
        return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, default=ROOT / "datasets/cloud-opsbench/native-v2")
    parser.add_argument("--upstream-root", type=Path,
                        default=Path(os.environ["CLOUD_OPSBENCH_UPSTREAM"]) if os.environ.get("CLOUD_OPSBENCH_UPSTREAM") else None)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(check(args.dataset_root, args.output, args.upstream_root), indent=2))


if __name__ == "__main__":
    main()
