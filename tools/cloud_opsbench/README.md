# Cloud-OpsBench offline releases

These tools prepare reproducible offline data packages. The complete release is
`native-full-v1`, reconciled against pinned GitHub and HF sources. The two-case
`native-v2` pilot remains the integration fixture. Native evidence, task files,
CLI discovery, operation surfaces, adaptive planning and deterministic outcome
scoring are integrated. Building and validating releases uses offline checks and
requires no model API calls or dependency installation.

See [native-v2 CLI integration](#native-v2-cli-integration) for current commands. The `pilot-v1` and `native-v1` instructions below describe preserved historical releases.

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

## Integration boundaries

- CLI registration, operation surfaces and adaptive planning are implemented with maintainer approval for `native-v2`, as described below.
- Option 3 propagates the incident ID to opt-in tool factories and resolves remote URL templates per request. Direct adapter and service use is available as described below.
- `src/ctxbench/phases/evaluation.py` accepts validators from the default registry. The upstream scorer is not registered there. The pilot calls upstream outcome scoring offline only.
- The framework has context-overflow classification, but the proposed preflight and recording semantics require compatibility validation. The byte profile alone is not an overflow signal.

Further framework adjustments require Michel's approval. Remaining work includes HF inventory reconciliation, full-release generation, actual rendered prompt profiling per model, cache-only evidence auditing, and native trajectory-score fixtures. The cropped representation belongs to a later phase.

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

The Option 3 shared-framework modification is in `src/ctxbench/runtime/runtime.py`. Local tool factories that explicitly declare `instance_id` receive the request's value. Existing factory signatures continue to work. Remote settings accept `{instance_id}` as a complete URL path segment in either `url` or `server_url`. The runtime percent-encodes the ID, resolves a request-local copy and supplies it to both the client runtime factory and provider-native MCP parameters. Static endpoints and caller configuration are preserved. No public artifact schema has changed.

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

## Native-v2 CLI integration

Approved continuation on 2026-12-05. The native builder now publishes `tasks.json` and `tasks.instance.json` alongside the unchanged native benchmark/process-label layout. The private Cloud-OpsBench manifest advances to schema 2; canonical framework artifact schemas remain unchanged. The historical `native-v1` release and its schema-1 in-memory task loading remain available for direct reproduction. New schema-2 releases require both task files and reject task definitions or bindings inconsistent with native metadata.

`tasks.json` declares `diagnose_root_cause`, its parameterized statement, tags and the pending `cloud-opsbench-scorer` identifier. `tasks.instance.json` binds opaque IDs to `query` and `namespace`. These are the task inputs consumed by the conventional loader. Public evidence is still read directly from native `raw_data/` and `code/`; there is no generated context directory or blocks artifact. The builder inventories both task files in `provenance/build.json` and retains atomic publication, exact rebuild comparison and rejection of different existing content.

```sh
.venv/bin/python tools/cloud_opsbench/build_native_dataset.py \
  --upstream-root /path/to/Cloud-OpsBench \
  --version native-v2 --output datasets/cloud-opsbench/native-v2
PYTHONPATH=src .venv/bin/python tools/cloud_opsbench/check_native_pilot.py \
  --dataset-root datasets/cloud-opsbench/native-v2
```

The pinned upstream checkout must still be clean and contain all 754 vocabulary-source metadata files plus the two pilot snapshots and process labels. Rebuilding the new release twice produced identical content. Native-v1 remains unchanged. The rendered context and instruction byte counts remain those reported above; complete rendered prompts now include shared instructions for inline as well as tool strategies.

### Discovery, surfaces and planning

The default registry resolves `ctxbench/cloud-opsbench` from conventional task packages. The shared dataset resolver was not changed. Local tool factories obtain their explicit deployment dependency from `CLOUD_OPSBENCH_UPSTREAM`; no machine path is added to the release or public task parameters. Inline planning/execution needs only the release. Tool planning and execution must use the approved pinned checkout; module integrity checks remain enforced at service creation.

`full_context` preserves all native evidence. An `operations` surface validates names against the pinned release's catalogs and retains the declared filter. Services remain scoped to the actual incident; schemas and catalogs are not merged between systems. Adaptive local-tool planning checks all distinct incidents selected by the workload and closes the services it constructs. A selected operation absent from an incident's catalog is rejected. Cloud-OpsBench does not provide `local_mcp`.

Shared package validation recognizes required `instance_id` factories without constructing an arbitrary incident service. Legacy factory signatures and internal exception propagation remain covered. A separately approved correction makes inline prompts include the same `# Dataset Instructions` block used by client tool strategies. This intentionally changes inline prompts for datasets supplying instructions, including RepoQA; prompts without instructions remain identical. Create fresh plans after changing framework code, following existing fingerprint rules.

All supplied examples use the `mock` provider and disable evaluation. Plan them with the installed command while selecting the working-tree module:

```sh
export CLOUD_OPSBENCH_UPSTREAM=/path/to/Cloud-OpsBench
PYTHONPATH=src .venv/bin/llmctxbench plan \
  tools/cloud_opsbench/examples/benchmark.json --output /tmp/cloudops-benchmark
PYTHONPATH=src .venv/bin/llmctxbench plan \
  tools/cloud_opsbench/examples/adaptive-local.json --output /tmp/cloudops-adaptive-local
PYTHONPATH=src .venv/bin/llmctxbench plan \
  tools/cloud_opsbench/examples/adaptive-remote.json --output /tmp/cloudops-adaptive-remote
```

Use fresh output directories. The benchmark produces six trials (two incidents × three configurations) in `trials.jsonl` plus `manifest.json` and `resolved.json`. Each adaptive example freezes four requests in `adaptive-plan.json` with a manifest and supporting workflow artifacts. Planning makes no provider calls and does not contact the remote server. For remote execution, deploy the incident-routed service described above with `--dataset-root datasets/cloud-opsbench/native-v2`.

Adaptive examples reuse `window_threshold`, `failed.context_overflow.rate`, a one-request sliding window and one attempt per request. A classified inline overflow at N selects tools at N+1; a successful tool response allows a return to inline. The `context_limit_tokens` mock parameter is a simulated provider limit, not a measured feasibility profile or a local preflight. The default mock model does not perform diagnostic tool calls. Acceptance tests inject a scripted offline model, exercise real local tool handlers, simulate the remote client factory and test interruption/resume. The separate eight-test pilot suite covers the real MCP SDK/HTTP protocol through ASGI. None of these mock diagnoses constitute scored research results.

### Inspect the current framework behavior

`check_framework_pilot.py` uses the public `ctxbench.api` (`load_dataset`, `plan`, `execute`, `status` and artifact readers). It preserves complete run directories for inspection through `llmctxbench`. No framework changes or model injection are needed.

```sh
PYTHONPATH=src .venv/bin/python tools/cloud_opsbench/check_framework_pilot.py \
  --dataset-root datasets/cloud-opsbench/native-v2 \
  --upstream-root /path/to/Cloud-OpsBench \
  --output /tmp/cloudops-framework-check
PYTHONPATH=src .venv/bin/llmctxbench status /tmp/cloudops-framework-check/inline
PYTHONPATH=src .venv/bin/llmctxbench status /tmp/cloudops-framework-check/adaptive-inline
```

Choose a fresh output directory outside the dataset release. Omit `--upstream-root` (and unset `CLOUD_OPSBENCH_UPSTREAM`) to run only the inline checks. The script uses the built-in mock provider and refuses definitions with other providers or enabled evaluation. On native-v2 it verifies two successful inline executions and four delivered static-policy adaptive requests, each with one attempt. Reexecuting completed runs must preserve their responses/requests. With upstream supplied, it also checks `GetAlerts` and filtering for both incidents and plans six benchmark trials and four requests in each adaptive tool configuration. It does not execute those tool candidates with the built-in mock, which cannot perform diagnostic tool calling.

`smoke-report.json` records the result and the paths contain the usual `trials.jsonl`, `adaptive-plan.json`, `manifest.json`, execution records and `responses.jsonl`. Tool checks and remote transport coverage are labeled separately. This script does not score diagnoses or test the MCP HTTP protocol. Evaluation remains unexecuted; an `eval` pending count in the generic status display is not evidence of scorer availability. Fallback, classified overflow, interruption/resume and MCP protocol acceptance are covered by the integration commands below.

The script was exercised on native-v2 with two inline mock successes, four delivered adaptive requests, successful local alerts on both incidents, and all three tool plans generated. Its own small-fixture tests exercise execution, status through the installed CLI, preservation of existing output directories, rejection of output inside the release and rejection of real providers/enabled evaluation:

```sh
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_cloud_opsbench_smoke.py
```

All four smoke tests passed; together with the native package and planning compatibility tests, the targeted run had 22 passes and no failures or skips. A subsequent installed-CLI `execute` on the completed inline run skipped both finished trials and preserved its two responses. This addition changes only dataset tooling, tests and documentation.

### Regression acceptance

```sh
PYTHONPATH=src .venv/bin/python -m pytest -q \
  tests/test_dataset*.py tests/test_adaptive*.py tests/test_cli.py \
  tests/test_runtime.py tests/test_runtime_instance_scope.py tests/test_ai.py \
  tests/test_lattes*.py tests/test_repoqa*.py \
  tests/test_incident_planning_compatibility.py tests/test_cloud_opsbench_package.py \
  tests/test_inline_dataset_instructions.py
CLOUD_OPSBENCH_UPSTREAM=/path/to/Cloud-OpsBench PYTHONPATH=src \
  .venv/bin/python -m pytest -q tests/test_cloud_opsbench_cli.py
CLOUD_OPSBENCH_UPSTREAM=/path/to/Cloud-OpsBench \
  CLOUD_OPSBENCH_DATASET=datasets/cloud-opsbench/native-v2 PYTHONPATH=src \
  .venv/bin/python -m pytest -q tests/test_cloud_opsbench.py
```

The expanded regressions include the original 102-test gate and the 186-test reference. New coverage checks conventional task loading, malformed releases, historical compatibility, CLI plans, Lattes/RepoQA planning and filtering, scoped and legacy factories, unchanged prompts without instructions, and overflow/fallback/recovery/resume. CLI acceptance requires the materialized native-v2 pilot and explicit upstream path; skips do not count as acceptance. The HTTP suite may require execution outside the sandbox because of its documented thread-to-event-loop wakeup restriction.

Acceptance on 2026-12-05: **481 expanded regressions, eight CLI/adaptive integration tests and eight pilot integration tests passed**, with no failures or skips in the final runs. This increment adds 32 tests across the four new test modules. The HTTP suite timed out inside the sandbox and passed outside it in 5.29 seconds with the same environment. Both native release checks passed, with unchanged payload sizes. Against source archived from `c398c2b`, complete benchmark trial rows and adaptive request/candidate/policy/window/seed/dataset contracts were identical for Lattes and RepoQA; implementation fingerprints intentionally change with source code. `git diff --check` passed. No dependencies, lockfiles or real providers were used or modified.

The published local native-v2 release has 56 files and derived `tree_digest` `f9903ad4049d5b8ef39fb7831fae96d6d8967095b72db301f4939768b10c895e`. Historical native-v1 retains 54 files and digest `8244e6829c24ae98057901188a49f8de1bc4e28ce8d340ef9f01795d92e35809`. These use `ctxbench.core.fingerprint.tree_digest`; per-file hashes are in each release's private build provenance. Dataset releases remain ignored by Git; the tracked builder and pinned checkout reproduce native-v2.

Scorer registration, HF reconciliation, full-release profiling, raw/cache information equivalence and official process-metric parity remain pending. No provider-backed study, context cropping or new overflow/preflight semantics are included.

## Native outcome scoring and optional comparison

The deterministic `cloud-opsbench-scorer` is registered for `llmctxbench eval`.
Historical statements above about pending scorer registration describe earlier milestones.
The evaluator runs in a disposable Python process using the existing environment.
`CLOUD_OPSBENCH_UPSTREAM` must point to revision
`0a9faaa95371e5272c936908010bf257e455d776`, with `evaluation.py` and all tracked
`evaluation_utils` Python modules present and matching Git. No installation is needed.
The package oracle is checked against the original process label.

`evals.jsonl` remains canonical. Its existing `details` object holds native CA, FA,
JRA, scorer revision, parsing information and `derived` provenance. Only the first
prediction receives credit. Native parsing accepts fenced JSON and normalizes case
and whitespace during comparison. Unparsed delivered answers receive native zeros.
Malformed prediction objects that crash native scoring produce an evaluation error
with unavailable metrics. Missing or inconsistent infrastructure aborts evaluation.
Use `eval --force` to retry an error already recorded by the existing resume logic.
JRA is exposed through existing primary-quality fields. Evaluation time includes
subprocess startup and validation and belongs to evaluation cost.

Reproduce a complete mock-only validation from the repository root with an existing
environment and materialized native-v2. Choose fresh output directories.

```sh
export PYTHONPATH=src
export CLOUD_OPSBENCH_UPSTREAM=/path/to/Cloud-OpsBench
export CLOUD_OPSBENCH_DATASET=datasets/cloud-opsbench/native-v2
.venv/bin/python tools/cloud_opsbench/check_framework_pilot.py \
  --dataset-root "$CLOUD_OPSBENCH_DATASET" --output /tmp/cloudops-scoring
.venv/bin/llmctxbench eval /tmp/cloudops-scoring/inline/responses.jsonl
.venv/bin/llmctxbench eval /tmp/cloudops-scoring/adaptive-inline/responses.jsonl
.venv/bin/llmctxbench metrics /tmp/cloudops-scoring/inline \
  --scorer-comparison --output /tmp/cloudops-scoring/comparison
.venv/bin/llmctxbench export /tmp/cloudops-scoring/inline/evals.jsonl \
  --scorer-comparison --output /tmp/cloudops-scoring/export-comparison
.venv/bin/llmctxbench metrics /tmp/cloudops-scoring/adaptive-inline \
  --scorer-comparison --output /tmp/cloudops-scoring/adaptive-comparison
.venv/bin/python -m pytest -q tests/test_cloud_opsbench_evaluation.py \
  tests/test_cloud_opsbench_cli.py tests/test_cloud_opsbench.py
```

The two optional CSVs are derived `scorer_requests.csv` and `scorer_comparison.csv`.
Both commands use the same implementation. Optional export treats `--output` as a
directory. The default export retains its existing file semantics. Comparison uses
the complete workload and rejects selectors. `metrics --scorer-comparison` generates
only the comparison tables, which can be placed in a separate directory.

Request rows retain scheduled incidents without delivery. Aggregate rows are grouped
by source run, configuration (benchmark) or complete policy configuration (adaptive),
and system, with an additional `all` group. Separate source runs stay identifiable.
Each native metric reports scored count, confirmed count, scored rate, scheduled rate
and evaluation coverage among deliveries. Missing scores remain blank in request rows.
Confirmed counts include only available scores. Review evaluation coverage before
interpreting scheduled rates. Token and duration summaries expose known counts, sums
and means so partial coverage remains visible. Request rows preserve provenance.
Adaptive cost uses all recorded attempts through the existing metrics implementation.
Benchmark costs sum recorded attempt results when available, with response fallback
for historical artifacts. The optional tables expose two duration indicators:

- `generationDurationMs` sums runtime execution durations of all generation attempts
  in both workflows, including failed attempts. A single observed attempt has
  `generationDurationProvenance=measured`; several have `derived`. If any attempt
  lacks a duration, the sum is unavailable. Historical benchmark responses provide
  a single-attempt fallback when execution records are absent. A recorded zero is
  retained. Requests without attempts have unavailable duration.
- `requestDurationMs` uses the adaptive ledger's complete request clock, including
  policy and online assessment. Benchmark attempt timestamps do not delimit that
  lifecycle, so benchmark request duration is unavailable. Adaptive records marked
  interrupted also have unavailable request duration because their clock may cover
  only a resumed invocation. Generation sums still include their recorded attempts.
  Provenance is explicit in `requestDurationProvenance`.

Both durations have aggregate `KnownCount`, `KnownSum` and `KnownMean` columns.
Known counts use all scheduled requests, including requests without delivery.
A request with partial generation timing contributes no generation total to these
aggregates. Empty populations have blank sums and means. Offline scorer time is
accounted for in evaluation artifacts.

These are derived CSV changes relative to commit 9437851: regenerate the optional
comparison tables to add generation duration and replace the ambiguous
`durationProvenance` column with `requestDurationProvenance`. Published datasets,
canonical JSONL schemas and standard report outputs retain their contracts.

Duration checks can run without an upstream checkout:

```sh
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_scorer_comparison_durations.py
```

To verify a run manually, generate the optional metrics and export tables in separate
directories using the commands above and compare both files with `diff -u`.
Benchmark rows should have blank `requestDurationMs` and unavailable request
provenance. Inspect `generationDurationMs` against the sum of each attempt's
`result.timing.durationMs`. For adaptive, compare request duration with the request
ledger, except for interrupted requests. See each duration's `KnownCount` before
comparing aggregate means.

The mock provider's textual responses usually score zero. These commands validate
artifact flow. Native tests supply controlled correct and partially correct answers.
Trajectory metrics, statistical confidence intervals and provider-backed studies are
separate work. Lattes and RepoQA use their existing standard evaluation and reports.

## Reconciled complete native release

`native-full-v1` selects all 754 incidents from the immutable HF index: 550 Boutique
and 204 Train-Ticket. GitHub remains the source of native snapshots, tools and
scoring at `0a9faaa95371e5272c936908010bf257e455d776`. The HF distribution is
`v1.0.1`, pinned by `hf-source.json` to
`6318b7dc500447628d4f4987c0a1685e36ff4b3f` and hashes of its four administrative
files. Acquisition downloads only these administrative files from HF.

Prepare a clean pinned GitHub checkout with complete `benchmark/` and
`process-label/` trees, the license and the tool/evaluator modules used by the pilot.
For an existing sparse checkout at the correct revision:

```sh
git -C /path/to/Cloud-OpsBench sparse-checkout add benchmark process-label
.venv/bin/python tools/cloud_opsbench/fetch_hf_index.py --output /tmp/cloudops-hf-index
.venv/bin/python tools/cloud_opsbench/reconcile_inventory.py \
  --upstream-root /path/to/Cloud-OpsBench --hf-root /tmp/cloudops-hf-index \
  --output /tmp/cloudops-reconciliation
PYTHONPATH=src .venv/bin/python tools/cloud_opsbench/build_native_dataset.py \
  --upstream-root /path/to/Cloud-OpsBench --hf-root /tmp/cloudops-hf-index \
  --version native-full-v1 --output datasets/cloud-opsbench/native-full-v1
PYTHONPATH=src .venv/bin/python tools/cloud_opsbench/check_native_release.py \
  --dataset-root datasets/cloud-opsbench/native-full-v1
```

`--hf-root` selects the complete index and is mutually exclusive with `--case-list`.
The reconciliation validates Git HEAD and clean status, three Git tree identities,
exact incident and file inventories, release/system/category counts, metadata fields,
all 25,596 native file hashes and sizes, license hash and all 754 oracle/label joins.
It also verifies indexed golden trajectory paths against Git. The native trees total
3,806,017,800 bytes. Reserve additional space for the checkout, Git object storage,
staging and a second build when checking determinism.

Full mode preserves the complete native trees, including the tracked
`benchmark/boutique/performance/.DS_Store` sidecar outside incident directories.
The adapter exposes each incident's `raw_data/` and `code/` through the existing
public-context contract. Private metadata, caches, labels, index rows and provenance
remain outside model evidence. Golden trajectory content is outside this release's
payload and its content verification is explicitly marked unperformed.

Before atomic publication, the builder validates all output hashes, HF hashes,
instance bindings, oracle equality and public context loading for every incident.
Provenance contains the exact HF administrative files, reconciliation report, ordered
case list and hashes of builder/helper/configuration sources. These are additive
private provenance artifacts. The native manifest stays at schema 2 and canonical
framework artifact schemas retain their contracts. Rebuilding identical contents is
a no-op; conflicting output is rejected. Build a second destination with the same
version and compare `ctxbench.core.fingerprint.tree_digest` for repeatability.

Pilot releases remain historical artifacts. The builder's own hash changes as its
code evolves; reproducing their exact historical build provenance requires the
historical builder commit. Regression tests compare their native file hashes and
contracts and verify deterministic output from the current builder. Existing pilot
verification and integration commands continue to use native-v2, while
`check_native_release.py` validates the complete package.

Small reconciliation tests run offline with synthetic Git/HF fixtures:

```sh
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_cloud_opsbench_reconciliation.py
```

For actual native tools, scoring and MCP acceptance use the earlier commands with
`CLOUD_OPSBENCH_UPSTREAM` explicit. Keep `CLOUD_OPSBENCH_DATASET` set to native-v2
for the two-case pilot tests. Skips are incomplete acceptance. Full-release prompt
profiling, raw/cache equivalence and process-metric validation remain subsequent
milestones. No provider calls are needed for release construction or validation.


Complete-release acceptance: 515 expanded offline regressions and 31 native
CLI/MCP/scorer/smoke tests passed without failures or skips. The eight reconciliation
fixture tests cover a stable report, duplicates, field/revision/hash mismatches,
missing files, an oracle mismatch in an otherwise consistent synthetic distribution,
sidecar preservation, deterministic rebuild and conflicting destination rejection.
Two complete builds validated all 754 contexts in staging and produced identical
`tree_digest` values:

`2ef98e7e9e88baf7f5da3589f81dde30802131bb69f1f9b9e95b3451005fb861`

The local release has 25,608 files including private provenance. Pilot digests remain
native-v1 `8244e6829c24ae98057901188a49f8de1bc4e28ce8d340ef9f01795d92e35809`
and native-v2 `f9903ad4049d5b8ef39fb7831fae96d6d8967095b72db301f4939768b10c895e`.
Public API loading and equality of pilot evidence, parameters, instructions and
oracles against the full release also passed. The release remains ignored by Git.

## Offline native initial-input profiler

`profile_native_prompts.py` captures the first generic `ModelInput` using the normal
`ProvisioningRuntime`, `Engine` and strategy implementations. A capture model returns
immediately. Tool discovery uses the pinned incident-local catalog and performs no
diagnostic calls. The historical `profile_context.py` remains available for blocks
releases. Run the native profiler explicitly, outside the normal experiment phases:

```sh
PYTHONPATH=src .venv/bin/python tools/cloud_opsbench/profile_native_prompts.py \
  --dataset-root datasets/cloud-opsbench/native-full-v1 \
  --upstream-root /path/to/Cloud-OpsBench \
  --output outputs/cloud-opsbench/native-full-v1-prompts
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_cloud_opsbench_profiling.py
```

Choose fresh output. Omitting upstream profiles inline only. Artifacts are published
atomically outside the dataset. `initial-inputs.jsonl` contains sizes and hashes,
with no prompt text. `summary.json` contains min, median, nearest-rank p95 and max
by strategy, system and category. `provenance.json` records dataset digest, profiler
and renderer source hashes and measurement scope. Context/task/instruction component
sizes overlap the prompt total and must not be added to it again. Tool-schema bytes
measure a deterministic generic JSON representation. Provider serialization and chat
framing remain unavailable, as do remote-MCP-specific initial inputs. Initial tools
measurements exclude the future observations and repeated model calls of an investigation.

The profiler always reports measured bytes and a separate
`bytesPer4TokensEstimated = ceil(initialContentBytes / 4)` with `estimated`
provenance. Add `--encoding o200k_base` (or another explicit tiktoken encoding) to
produce `initialContentTokens` with `derived` provenance. This sums tokenizer counts
of the captured system, prompt and generic tool-schema texts. `promptTokens` and
provider framing stay unavailable because provider wire serialization is outside this
capture. Feasibility stays unknown until model limits, provider overhead and output
reservation are specified. `summary.json` contains both counted-token and estimated
token distributions. Provenance records the encoding and tiktoken version.

`tiktoken` is declared in the project's dev extra in pyproject.toml and pinned by
uv.lock. Enter `nix develop` to use the uv2nix environment. The first use of an encoding
may download its vocabulary to the tiktoken cache, so populate it before running
without network access. No model API is involved. Example:

```sh
nix develop
export TIKTOKEN_CACHE_DIR=/tmp/cloudops-tiktoken-cache
python -c 'import tiktoken; tiktoken.get_encoding("o200k_base")'
python tools/cloud_opsbench/profile_native_prompts.py \
  --dataset-root datasets/cloud-opsbench/native-full-v1 \
  --upstream-root /path/to/Cloud-OpsBench --encoding o200k_base \
  --output outputs/cloud-opsbench/native-full-v1-prompts-o200k
```

Encoding selection is an explicit study configuration. Using o200k_base here provides
a reference profile and does not establish a matching tokenizer for other model
families. Compare the byte-based estimate with counted tokens on representative data
before relying on it. It can overestimate or underestimate and is not an overflow
safety margin. The profile is an offline study artifact and is not read by adaptive policies.
Current incident identity, category, length and predicted overflow must remain outside
policy decisions. The same environment/history/seed must yield the same decision
when the current request changes.

The native-full-v1 run produced 1,508 initial inputs for 754 incidents. Decimal MB
summaries for inline were median 1.059, p95 13.743, max 24.801. Boutique median was
0.892 MB and Train-Ticket median 5.511 MB. Boutique performance median was 23.928 MB,
while Boutique startup median was 0.392 MB. There were 305 inline inputs above 4 MB
and 34 above 16 MB. These byte thresholds describe workload size, not observed
overflow. Context accounted for at least 99.35% of inline initial bytes. Local-function
initial inputs ranged from 11,601 to 14,029 bytes, with 12 tools for Boutique and
10 for Train-Ticket. Their later investigation costs require execution measurements.

For workload preparation, use a seeded shuffle of the natural 550/204 system mix as
a primary sequence. Additional workloads can balance systems, stratify size quantiles
within each system/category, or alternate blocks of small and large cases to assess
recovery after distribution changes. Preserve labels and grouping in offline workload
construction. Freeze the same request order and seed for every compared strategy or
policy. Category and size are correlated, so report both when interpreting size effects.
Balanced and natural-mixture workloads have different populations and should be reported
as distinct experiments. These suggestions do not create workload plans automatically.

The o200k_base reference run (tiktoken 0.14.0) profiled all 754 incidents and both
initial input strategies. Inline counted-content tokens had median 331,484.5,
p95 4,731,790 and max 8,696,217. Local-function initial inputs had median 2,723,
p95 3,345 and max 3,352 tokens, before provider framing and later observations.
The bytes/4 estimate underestimated inline counts in 750/754 cases. Per-incident
relative errors `(estimate/count - 1)` had median -19.78%, minimum -35.04% and
maximum +3.64%. Median error was -17.23% for Boutique and -28.71% for Train-Ticket.
These results calibrate the heuristic for this corpus and encoding only.

Environment validation built and imported tiktoken through `nix develop`, and
`uv lock --check --offline` passed. The lock adds tiktoken 0.14.0 and regex
2026.12.2. The profiler/tokenizer tests and expanded offline regressions passed
with 519 tests and no skips. No provider calls were used.

## Offline information audit

`audit_information.py` executes deterministic, bounded diagnostic calls through the
native adapter and compares observations with its public context. Validate the pilot
before running the full release. Use fresh output directories.

```sh
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_cloud_opsbench_audit.py
PYTHONPATH=src .venv/bin/python tools/cloud_opsbench/audit_information.py \
  --dataset-root datasets/cloud-opsbench/native-v2 \
  --upstream-root /path/to/Cloud-OpsBench \
  --output outputs/cloud-opsbench/audit-pilot
PYTHONPATH=src .venv/bin/python tools/cloud_opsbench/audit_information.py \
  --dataset-root datasets/cloud-opsbench/native-full-v1 \
  --upstream-root /path/to/Cloud-OpsBench \
  --output outputs/cloud-opsbench/audit-full
```

The default sample limit is three sorted cache entries per operation, three sorted
public log services per incident and three public files per application. Change it
with `--sample-limit`. Cache-derived arguments are labeled private and establish
backend coverage only. A missing-port connectivity probe is generated from a cached
service and checked against the exact cache key. Every incident records its complete
catalog, tested and untested operations, cache inventory and public denominators.

`findings.jsonl` preserves observations, errors, arguments, argument provenance,
classification and supporting references. `coverage.json` records the sampled
reverse coverage for logs and code. `summary.json` aggregates calls and affected
incidents and records the actual dataset tree digest, upstream revision and auditor
hash. Publication uses a staging directory. Observations are written incrementally.

The public GetRecentLogs schema exposes no `lines` argument. Its fixed limit is 50
records per source, with separate current, previous and proxy sources. The auditor
reconstructs this output from public logs and compares the official string rendering.
The requested two-limit experiment cannot be performed through this public schema.
Source-file comparison accepts the universal-newline transformation used by the
upstream reader. Alerts are decoded from the official Python string representation
and compared by field against public alert data. Empty-cache defaults are identified
using private cache state. A missing connectivity key producing `Connection failed`
is distinguished from a stored result with that text.

Generic exact whole-value matches locate public content, including Kubernetes
snapshots. Other results remain indeterminate and require semantic inspection.
Unmatched fields do not establish cache-only information or a contradiction.
Reverse counts apply to the selected log services and source files. A failed or
unsupported log call contributes no measured retrieved count; inspect its finding
before interpreting coverage. Catalogue coverage and argument coverage are separate.
These reports establish bounded checks and do not certify full informational
 equivalence across all possible diagnostic calls.

Historical `audit-pilot-v1` and `audit-full-v1` results used invalid list/string and
alert comparisons and unsupported `lines` arguments. Their classifications must be
excluded from research conclusions. Regenerate results with this implementation.

The corrected run is `outputs/cloud-opsbench/audit-full-v2`, validated first with
`audit-pilot-v3`. It processed all 754 incidents and 40,708 calls. Every incident's
catalog operation was exercised at least once. Argument coverage uses the bounded
sampling rule above. The verified full tree digest is
`2ef98e7e9e88baf7f5da3589f81dde30802131bb69f1f9b9e95b3451005fb861`.

All 2,262 selected log calls matched independent public reconstruction. They returned
82,345 normalized records from 1,531,260 records in the selected service sources.
These counts describe the fixed 50-record projection for the sampled services.
All 14,850 sampled code files were recoverable, including 550 universal-newline
transformations. The full code population contains 20,900 files. Resource and
description observations had 4,524 exact public whole-value matches.

Of the 754 alert calls, 331 reproduced the public alert object with 7,922 matching
leaf fields. The other 423 produced the upstream default from an empty cache entry.
Each incident included three recorded connectivity argument sets and one confirmed
missing key. All 754 missing keys produced `Connection failed`. Stored connectivity
responses and the other unmatched observations remain indeterminate under the
implemented comparisons. They require semantic source mapping before claiming
information equivalence or exclusive cache evidence. The audit does not authorize
changes to native evidence or upstream behavior.

Five auditor regression tests and the existing native local-tool parity test passed.
The pilot covered all 12 Boutique and 10 Train-Ticket operations. Its 27 sampled
source files were recoverable. No model APIs were used.

## Common canonical evidence release

`build_canonical_dataset.py` builds Option 1 from a native release using the three
Suite modules at the pinned upstream revision. It runs upstream `verify_fixture`,
retains public alerts, replaces source case identities with opaque IDs and verifies
that paginated local reads reconstruct every inline file. Publication is atomic.
Use a fresh destination; the builder rejects existing destinations.

```sh
PYTHONPATH=src .venv/bin/python tools/cloud_opsbench/build_canonical_dataset.py \
  --source datasets/cloud-opsbench/native-v2 \
  --upstream /path/to/Cloud-OpsBench \
  --output datasets/cloud-opsbench/suite-canonical-pilot-v1 \
  --version suite-canonical-pilot-v1
```

For the full collection, use source `native-full-v1` and destination/version
`suite-canonical-full-v1`. PyYAML must already be available. Git objects for
`suite/sources/cloudopsbench/{convert_case,tool_api,verify_cases}.py` must be present
in the pinned checkout for offline builds. Private conversion provenance records
source hashes, the source release digest, adjustments and per-case verification.
Canonical evidence contains decoded converted text files and public alerts. It
excludes source metadata/oracles and original process annotations.

The initial canonical catalog consisted of `ListEvidence` and `ReadEvidence`; these now form the explicit `evidence` surface described below. List all paths using
`nextOffset`, then read text using character offsets and `nextOffset`. A null cursor
marks completion. Empty files and absent files have distinct responses. Local tools
and the existing routed MCP server use the same implementation. The converted
release is self-contained for execution; scoring still requires the pinned evaluator.

```sh
PYTHONPATH=src .venv/bin/llmctxbench plan \
  tools/cloud_opsbench/examples/canonical-benchmark.json --output /tmp/canonical-plan
PYTHONPATH=src .venv/bin/python -m ctxbench.adapters.cloud_opsbench.mcp_server \
  --dataset-root datasets/cloud-opsbench/suite-canonical-pilot-v1
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_cloud_opsbench_canonical.py
```

The initial three canonical examples retained mock models and the pilot workload; the current six examples and surfaces are documented below.
Fresh plans are required for the new dataset version and operation catalog.
The native Suite diagnostic API is not deployed by this integration. Generic
retrieval provides a direct coverage guarantee for the full canonical corpus.
Inline serialization overhead and tool pagination overhead differ and must be
measured. Limited attempts may prevent the model from retrieving all accessible
records. Outcomes can use the existing CA/FA/JRA scorer; official trajectory scoring
must be reconsidered for this catalog. Upstream fixture verification establishes
its documented checks, not complete preservation of all native semantics.

Option 1 acceptance published `suite-canonical-full-v1` with 754 incidents and
86,074 public canonical files. All passed upstream fixture verification and exact
reconstruction through paginated local reads. Serialized canonical JSON totals
3,901,522,485 bytes. The full release digest is
`592553187cf4cf912e40a29fab37750e93f292c016539743e30764e3bdbc4c5c`.
Two independent pilot builds produced digest
`b92b9c75dc67db70b096164b184d41c7ce183299519b8ae9a607acc32eb9257c`.

Conversion provenance records 12 unsupported Kubernetes commands across three
incidents, all using the literal selector `-l <none>`. Their command strings remain
listed in conversion metadata; their captured outputs are omitted by the Suite
converter. This is a fidelity limitation relative to native evidence, shared by
all canonical strategies. The upstream verifier and canonical access checks do
not establish diagnostic sufficiency or equivalent JRA to the native benchmark.

Validation included 140 existing/offline regressions, three canonical tests covering
Unicode/empty/missing pagination, normal inline/local runtime and concurrent real
HTTP MCP protocol parity, three CLI plans and two controlled correct outcome scores.
The HTTP MCP test passed outside the sandbox after the known sandbox thread/event
loop blockage. No paid providers were used. Research experiments still require
model/context/output-budget choices and a new profile for this representation.
Inspection of all twelve omitted native outputs found the same shell syntax error
(`/bin/sh: 1: Syntax error: end of file unexpected`). They contain failed command
execution records rather than captured Kubernetes resource content. MCP protocol
validation used the SDK over an in-process ASGI HTTP transport; external provider
network access remains a deployment check.

## Canonical diagnostic and evidence surfaces

The canonical backend now offers adapted diagnostic operations over the same public
map used inline. The primary mixed-system `diagnostic` surface has eight operations;
`evidence` preserves ListEvidence/ReadEvidence and complete pagination. A Boutique
example adds the two source-code operations. Explicit named MCP routes enforce each
catalog on discovery and invocation, including for provider-native clients.

See [the operation/source matrix, contracts and verification report](CANONICAL_SURFACES.md)
for the complete operation lists, approved log projection, server URLs, commands,
coverage denominators and limitations. Use the six `canonical-*.json` examples;
they use mock models and small budgets for smoke testing. The original three now
select diagnostic, while `*-evidence.json` selects the alternative explicitly.

Acceptance artifacts are `outputs/cloud-opsbench/surfaces-{pilot,full}-v2` and
`surfaces-validation-v1`. Full evidence retrieval reconstructed 86,074 files in all
754 incidents; the verifier made 402,591 calls. Diagnostic coverage is partial for
logs and sampled for Kubernetes, with full comparisons for the other implemented
families. The combined offline suite passed 151 tests without skips. Release digest
and native scoring contracts are unchanged. This does not establish research model
quality, native semantic parity or official trajectory-metric validity.

## Canonical v2: original log order and captured summaries

Follow [the v2 runbook](CANONICAL-V2-RUNBOOK.md) to build, verify and plan the new
release. Use `build_canonical_dataset.py --format-version 2` and
`verify_canonical_v2.py`; format 1 remains the builder default. Full v2 conversion
requires a current passed pilot report via `--pilot-report`.

V2 retains raw log JSON without ordering changes or duplicate converted logs, and
exports only captured GetErrorLogs/GetClusterConfiguration results plus the public
tool contract. Its three handlers reproduce native observation text. V1 retains
its historical catalog and log projection. The six `canonical-v2-*.json` examples
use the v2 pilot; schema/version, strict argument behavior and metric limits are
specified in the runbook.

The full release `datasets/cloud-opsbench/suite-canonical-full-v2` has passed its
independent verification for all 754 incidents: 37,246 exact native observations,
3,016 strict-schema checks and 71,572 fully reconstructed evidence files. Original
logs are preserved byte for byte. Construction took 594.53 s and verification
147.05 s (measured). See `outputs/cloud-opsbench/canonical-v2-full-parity.json` and
`outputs/cloud-opsbench/canonical-v2-full-validation/` for local acceptance artifacts.
MCP/runtime coverage remains the prior 115-test pilot suite; full parity runs local
functions. Model quality and official trajectory metrics remain unverified.

## Canonical v2 prompt profile and real-provider smoke preparation

The profiler supports canonical releases without an upstream tool dependency and
separates full inline, common diagnostic functions and evidence functions. Derived
profile schema 2 adds `surface` and reports canonical UTF-8 family sizes rather than
native-directory sizes for canonical releases. Token counts remain generic initial
content counts; provider framing and full tool trajectories are not measured.

See [the small real-pilot guide](CANONICAL-V2-REAL-PILOT.md) for the complete profile,
deterministic two-system selection, GPT-5.4 nano definition, mock validation, staged
execution and acceptance criteria. `prepare_canonical_v2_pilot.py` writes definitions
and selection provenance only; it never executes paid providers. This is a technical
readiness sample, not a representative quality comparison.
