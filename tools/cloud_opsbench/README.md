# Cloud-OpsBench offline pilot

This tool builds a data package through offline preparation. Framework integration is pending maintainer decisions. No model API calls or dependency installation are needed for the default build and byte profile.

## Reproduce the pilot

Obtain a clean checkout of the official repository at the revision in `source.json` (including its license, both cases in `pilot-cases.txt`, their `process-label` directories and `agents/cloudops_agent/evaluation_utils`). A full clone is also supported. The pilot uses GitHub snapshots directly; it does not claim a verified join to a Hugging Face revision.

From the LLMContextBench repository root:

```sh
python tools/cloud_opsbench/build_dataset.py \
  --upstream-root /path/to/Cloud-OpsBench \
  --version pilot-v1 --output datasets/cloud-opsbench/pilot-v1
python tools/cloud_opsbench/profile_context.py \
  --dataset-root datasets/cloud-opsbench/pilot-v1 \
  --output outputs/cloud-opsbench-pilot/profile
.venv/bin/python tools/cloud_opsbench/check_pilot.py \
  --dataset-root datasets/cloud-opsbench/pilot-v1 \
  --upstream-root /path/to/Cloud-OpsBench
```

The builder uses Python's standard library. The check also requires the existing LLMContextBench environment. The optional `--encoding` profiler flag requires an already installed tiktoken with its encoding cached; omit it for a strictly offline byte profile. It counts the inline payload, with unavailable full prompt tokens and unknown model feasibility. It does not estimate consumed provider usage.

The default selection has exactly one case per system. `--case-list` supports another explicit selection from the pinned checkout. A full-release case list and Hugging Face reconciliation are still required for a 754-case release. Output creation uses a staging directory. Rebuilding identical content is a no-op; different existing content is rejected. Releases are ignored by Git and contain their own license and provenance.

## Package and public evidence

`tasks.json` and `tasks.instance.json` associate a reusable task with opaque incident IDs. `context/<id>/blocks.json` contains all UTF-8 text from `raw_data/` followed by `code/`, ordered by path within each family. Original contents are preserved after a public relative filename header. `snapshots/<id>/` preserves the native backend directory. `evaluation/<id>/` holds the oracle and process annotation. `provenance/instances.json` inventories public paths, digests and sizes; `provenance/build.json` hashes every output other than itself and pins the builder and upstream revision. Source keys and administrative paths are private provenance. Public blocks omit metadata, tool cache, process labels and trajectories. Real diagnostic clues remain intact.

The generic framework package can load these blocks, but CLI tool and scorer integration is pending. `cloud-opsbench-scorer` is the intended validation identifier; it is not registered. Do not interpret successful package loading as a working `llmctxbench eval` integration.

## Pilot outcome, 2026-12-03

The pinned revision is `0a9faaa95371e5272c936908010bf257e455d776`.

| Incident | Rendered public payload bytes |
|---|---:|
| boutique/admission/1 | 930,042 |
| trainticket/service/25 | 4,060,515 |

These are two individual cases, not estimates of system-wide sizes. Payload delimiters are included. Full chat overhead, task text and answer reservation are excluded. The first case includes source files as well as raw telemetry. The second has raw telemetry. The check verifies hashes, byte-for-byte decoded source retention, deterministic rebuilding, generic block loading, and the native evaluator's correct top-1 and wrong-top-1/correct-top-2 outcomes. It does not establish trajectory-metric parity or tool/MCP parity.

## Integration decisions required

- CLI discovery currently initializes only Lattes and RepoQA in `src/ctxbench/adapters/registry.py`. New package registration requires a maintainer decision.
- Option 3 now propagates the incident ID to opt-in tool factories and resolves remote URL templates per request. Direct adapter and service use is available as described below. CLI discovery is still separate.
- `src/ctxbench/phases/evaluation.py` accepts validators from the default registry. The upstream scorer is not registered there. The pilot calls upstream outcome scoring offline only.
- The framework has context-overflow classification, but the proposed preflight and recording semantics require compatibility validation. The byte profile alone is not an overflow signal.

Report these points for Michel's approval before any adjustment. Remaining independent work includes HF inventory reconciliation, full-release generation, actual rendered prompt profiling per model, cache-only evidence auditing, and native trajectory-score fixtures. The cropped representation belongs to a later phase.

## Native adapter milestone, 2026-12-05

The approved adapter reads the original `benchmark/<system>/<category>/<case>/` tree. Use `build_native_dataset.py` for new releases. It copies selected snapshots and process annotations without reorganizing them and writes a private `cloudopsbench.manifest.json`. The manifest maps opaque IDs to native paths and pins a complete root-cause vocabulary. The adapter constructs task bindings and public JSON in memory; no tasks, parsed-context or blocks files need to be generated for it.

The input checkout must contain **all tracked benchmark metadata files** from the pinned revision, even for the two-case pilot. This prevents a sparse checkout from narrowing the vocabulary to the pilot answers. Snapshot evidence and process labels are needed only for selected incidents. The build records the hashes of all 754 vocabulary-source metadata files; the pinned release yields 57 distinct labels. JSON evidence is decoded as objects and arrays while retaining original filenames. CSV and source files retain their complete UTF-8 content. Native snapshot metadata, cache and process labels remain outside public context. A source can still reveal its own failure through legitimate diagnostic evidence.

```sh
.venv/bin/python tools/cloud_opsbench/build_native_dataset.py \
  --upstream-root /path/to/Cloud-OpsBench \
  --version native-v1 --output datasets/cloud-opsbench/native-v1
PYTHONPATH=src .venv/bin/python tools/cloud_opsbench/check_native_pilot.py \
  --dataset-root datasets/cloud-opsbench/native-v1
```

The explicit `PYTHONPATH` selects the working-tree module when the installed environment points at an older package build. Direct use from that environment:

```python
from ctxbench.adapters.cloud_opsbench import CloudOpsBenchDatasetAdapter

package = CloudOpsBenchDatasetAdapter("datasets/cloud-opsbench/native-v1")
instance_id = package.list_instance_ids()[0]
context = package.get_context(instance_id, "diagnose_root_cause", "json")
instructions = package.dataset_instructions()
```

`json` and `native_json` select the complete raw context. The adapter advertises generic full-context capability only. Local tool provisioning and routed MCP are implemented for direct runtime use under Option 3. Operation-surface discovery through planning, scorer CLI discovery and framework registration remain separate integration milestones. The original pilot scripts remain for reproducing the historical pilot-v1 and have not been repurposed.

Native verification checks both systems, output hashes, equality with each public native file, deterministic framework serialization, oracle access, public context boundaries, unknown IDs/tasks, unsupported representations and manifest traversal rejection. It uses no paid provider. Results with the current framework renderer are 928,135 context bytes for Boutique and 4,057,213 for Train-Ticket, plus 1,925 bytes of shared instructions. These are UTF-8 byte sizes, excluding the task and chat framing. Tokens and model feasibility remain unavailable.

## Option 3 runtime and multi-incident MCP

The sole shared-framework modification is in `src/ctxbench/runtime/runtime.py`. Local tool factories that explicitly declare `instance_id` receive the request's value. Existing factory signatures continue to work. Remote settings accept `{instance_id}` as a complete URL path segment in either `url` or `server_url`. The runtime percent-encodes the ID, resolves a request-local copy and supplies it to both the client runtime factory and provider-native MCP parameters. Static endpoints and caller configuration are preserved. No public artifact schema has changed.

For local tools, construct the adapter with an explicit upstream checkout and let the runtime pass the ID. Direct use is also possible:

```python
package = CloudOpsBenchDatasetAdapter(
    "datasets/cloud-opsbench/native-v1", upstream_root="/path/to/Cloud-OpsBench"
)
service = package.tool_provider(instance_id=package.list_instance_ids()[0])
try:
    catalog = service.list_tools()
    observation = service.call_tool("GetAlerts", {})
finally:
    service.close()
```

The loader verifies the approved upstream Git revision and the exact committed contents of the three imported modules (`tools/snapshot.py`, `tools/cloudops.py`, `runtime/core.py`). It imports these into a private namespace without changing `sys.path`. It does not copy or rewrite the official handlers or `ToolExecutor`. The native builder and ignored releases remain unchanged. The upstream checkout is a required deployment dependency for tools; inline needs only the release.

Launch one service for the entire release:

```sh
PYTHONPATH=src .venv/bin/python -m ctxbench.adapters.cloud_opsbench.mcp_server \
  --dataset-root datasets/cloud-opsbench/native-v1 \
  --upstream-root /path/to/Cloud-OpsBench --host 127.0.0.1 --port 8000
```

Use these candidate parameters for remote MCP:

```json
{"mcp_server": {"transport": "streamable_http", "server_url": "http://127.0.0.1:8000/incidents/{instance_id}/mcp", "server_label": "cloud-opsbench"}}
```

`create_app(package)` creates one MCP server and one stateless HTTP session manager. Each HTTP request validates its opaque ID against the manifest before dispatch. Discovery and invocation resolve the same native case, with the original system/category-dependent catalog. A context variable carries only the validated request scope; filesystem reads and upstream calls run in worker threads. There is no shared current incident or mutable investigation state. Unknown IDs return HTTP 404 before loading tools or evidence. The service does not expose a local MCP adapter.

Local and remote calls use the same upstream executor. This intentionally preserves its filtering of extra arguments, handler-specific validation, empty observations and errors. In particular, an upstream observation beginning with `Error:` remains an ordinary successful observation when the official executor marks it successful. Additional MCP JSON-schema validation is disabled to avoid changing that behavior.

Attempt budgets (`max_steps`), ordered traces and recovery remain owned by the existing client tool loop. The HTTP service retains no attempt counters or traces between requests. Tests exercise concurrent attempts on the same case as well as distinct cases. Provider-native execution retains each provider's existing budget/trace semantics; these mocks validate the resolved outgoing address, without claiming complete provider-native trajectories or official process-metric parity.

### Offline acceptance

```sh
PYTHONPATH=src .venv/bin/python -m pytest -q \
  tests/test_runtime.py tests/test_lattes*.py tests/test_repoqa*.py tests/test_adaptive_workflow.py
PYTHONPATH=src .venv/bin/python -m pytest -q \
  tests/test_runtime_instance_scope.py tests/test_ai.py tests/test_adaptive_contracts.py
CLOUD_OPSBENCH_UPSTREAM=/path/to/Cloud-OpsBench PYTHONPATH=src \
  .venv/bin/python -m pytest -q tests/test_cloud_opsbench.py
PYTHONPATH=src .venv/bin/python tools/cloud_opsbench/check_native_pilot.py \
  --dataset-root datasets/cloud-opsbench/native-v1
```

`CLOUD_OPSBENCH_DATASET` optionally overrides the native pilot root. Without the explicit upstream path or the materialized release the eight integration tests skip; that is not a successful pilot acceptance. HTTP coverage uses the real MCP SDK and HTTP protocol through an ASGI transport without opening a network port. It verifies A/B/A discovery and calls, concurrent cases and same-case attempts, successful calls, empty results, invalid arguments and unknown tools/IDs. Benchmark and adaptive request construction are checked with both pilot IDs, and OpenAI, Claude and Gemini payload builders receive the resolved URL without a real provider call.

The 2026-12-05 baseline had 102 passes. After Option 3, that suite and the additional runtime/AI/adaptive-contract suites had 186 passes. The eight native integration tests passed with the pinned checkout, and native verification passed for both systems. There were no failed or skipped tests in these acceptance runs. The sandbox prevented thread-to-event-loop wakeups, also reproduced without MCP using `asyncio.to_thread`; the HTTP integration acceptance was run outside the sandbox in the same Python environment. No dependency installation or paid provider calls were performed.

Remaining work includes CLI/operation-surface discovery, scorer registration, HF reconciliation, full-release generation/profiling, raw/cache information auditing and official trajectory-metric validation. Those milestones are not claimed by this acceptance. Framework changes beyond Option 3 still require Michel's approval.
