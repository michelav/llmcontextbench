# Cloud-OpsBench integration plan

Study design under discussion (2026-12-11): [adaptive experiment plan](ADAPTIVE-STUDY.md).
Future operational improvements: [workflow usability sprint](../workflow-usability/README.md).

Current continuation guidance (2026-12-08): [next steps and execution instructions](NEXT-STEPS.md).
The milestones below retain their historical status; later approvals and deliveries supersede earlier pending items.

Initial proposal on 2026-12-03. The first study asks whether choosing a context provisioning strategy before each incident reduces token use or latency while preserving joint root cause accuracy. One adaptive request represents one incident. Tool calls belong to the selected candidate's investigation. The policy makes its next decision at the next request.

## Scope and maintainer approval

This plan authorizes Cloud-OpsBench dataset integration only. Implement the package, dataset-specific adapter, build and profiling tools, fixtures, documentation and experiment definitions through existing LLMContextBench extension points. Option 3 below defines the sole planned change to the shared framework. Treat the rest of the shared framework as stable. This applies to the CLI, registry and discovery implementation, execution runtime, provider and MCP adapters, adaptive policies and signals, evaluation/export machinery and canonical artifact schemas.

**Approved continuation, 2026-12-05:** Michel additionally authorized CLI registration, operation surfaces, package validation and adaptive capability checks for incident-scoped factories. The release must use conventional `tasks.json` and `tasks.instance.json` while preserving native evidence; no shared resolver change is authorized or needed. After inspection revealed that inline omitted `dataset_instructions`, Michel separately approved adding the existing tool-strategy instruction block to inline prompts, with regressions for datasets with and without instructions. All other framework changes remain subject to the approval rule below.

**If any further incompatibility is found, report it to Michel before making any corrective adjustment.** Pause the affected work and provide the intended behavior, the observed behavior and evidence (code location or minimal reproduction), affected strategies or results, and possible resolutions with their compatibility and research implications. State which decision is needed and wait for Michel’s explicit approval. This includes dataset-side workarounds that would change experiment semantics. Independent dataset work can continue. A pilot requirement or acceptance criterion below is a compatibility check, not authorization to patch the framework.

## Dataset design approved on 2026-12-05

1. **Release and identity.** Use an immutable GitHub revision for snapshots, tool code and evaluation. Reconcile every case key with the pinned [Hugging Face index](https://huggingface.co/datasets/LLM4Ops/Cloud-OpsBench) before reporting full coverage (550 Boutique and 204 Train-Ticket incidents). Keep the public instance ID opaque. Record both revisions, file hashes and the private mapping from instance ID to original case key.
2. **Native storage and inline access.** Implement `CloudOpsBenchDatasetAdapter` against the existing `DatasetPackage` contract. Read the original directory layout directly. For a selected incident, expose its query and namespace as task parameters and read all public evidence in `raw_data/` and available `code/` on demand. Preserve nested filenames and directories, JSON keys, arrays and values, CSV headers and rows, and source text. Strip the private case prefix from model-visible paths. Assemble the public representation in memory and version its deterministic serialization. No blocks.json or intermediate converted evidence file is part of this design. Keep the tool cache private to the diagnostic backend. Audit cached observations against raw data and report information differences between strategies.
3. **Shared prompt.** Require the official structured final answer with `top_3_predictions`, `fault_object` and `root_cause`. Include the complete public canonical root-cause vocabulary from the pinned release in identical order and spelling for every incident and strategy. Verify its coverage against the release offline, version the instructions and include them in token counts. Keep the actual case category, oracle, process labels and reference trajectories private.
4. **Diagnostic tools.** Use the same pinned upstream registry, argument validation, handlers and error semantics for local functions and remote MCP. Bind the local service to its incident before listing tools. Deploy one persistent Streamable HTTP service per deployment with route `/incidents/<instanceId>/mcp`. Resolve IDs through the manifest for both tool discovery and invocation. Keep case IDs outside model-generated arguments. Isolate budgets and traces by attempt, including concurrent attempts on one case. Compare calls against the official single-case server.
5. **Offline scoring first.** Import the official evaluator from the pinned upstream checkout. Score first-hypothesis CA, FA and JRA for all strategies. For complete tool traces also compute MC, EOC, ECR, EE, Steps and RAR from ordered calls, arguments, observations and errors. Mark trajectory scores inapplicable for inline and unavailable for incomplete traces. Validate parity before reporting research results. Native CLI scorer registration remains subject to separate approval.
6. **Adaptive workload.** Keep oversized cases. Profile complete prompts offline and distinguish predicted excess from observed provider overflow. In the primary study a classified overflow on incident N can select a tool candidate on N+1. Assess any local preflight separately. Choose the model, context limit and output reservation after inspecting sizes. Introduce a budgeted inline candidate only in phase 2, selecting native records in memory from the same incidents.

## Option 3 implementation and regression gate

Start on `feat/cloud-opsbench` in the existing checkout. Reuse the native two-case pilot. The benchmark and adaptive entry points already supply `RuntimeRequest.instance_id`.

1. Capture a baseline before editing runtime code. Record passes, failures and skips. Use the same environment and commands after implementation.

   ```sh
   PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_runtime.py tests/test_lattes*.py tests/test_repoqa*.py tests/test_adaptive_workflow.py
   PYTHONPATH=src .venv/bin/python tools/cloud_opsbench/check_native_pilot.py --dataset-root datasets/cloud-opsbench/native-v1
   ```

   Baseline on 2026-12-05 before runtime changes: 102 tests passed. The native pilot check passed for Boutique and Train-Ticket.

2. In `src/ctxbench/runtime/runtime.py`, pass the request ID to the local tool-provider factory when its signature declares `instance_id`. Preserve operation filtering and propagation of exceptions from inside the adapter. The Cloud-OpsBench provider resolves the ID through the release manifest and retains that scope for discovery and invocation. Keep mutable attempt state private to each investigation.
3. For remote MCP, support the literal marker `{instance_id}` as one URL path segment in the existing server address settings. Resolve it once per request, encode the ID as a single segment and supply the resolved configuration to both the runtime factory and the provider-native MCP path in `AIRequest.params`. Preserve static URLs, filters and the caller's configuration. Configure the incident route in the Cloud-OpsBench deployment. One persistent service resolves the ID before listing or invoking upstream tools. Unknown IDs must fail before evidence is returned.
4. Exercise Lattes and RepoQA through the runtime with offline fixtures. Verify inline evidence and local tool catalogs, arguments, operation filters and results against their existing contracts. Cover both URL aliases (`url` and `server_url`), fixed remote endpoints and existing local MCP behavior. Add targeted tests where existing suites omit these paths.
5. Through benchmark and adaptive request construction, test both pilot IDs against the same URL template. Capture the address in both remote execution paths with mocks and verify that successive requests retain the original template. Interleave discovery and calls across the pilot incidents, then exercise concurrent attempts on the same incident. Validate local/remote parity and attempt isolation as specified below. Repeat the baseline and report new failures, newly skipped coverage or unverified paths before declaring acceptance.

## Delivery and acceptance

- Prepare the read-only release at `datasets/cloud-opsbench/<version>/`. Preserve `benchmark/<system>/<category>/<case>/` and corresponding `process-label/` paths. Add package identity, task bindings, shared instructions, provenance and license alongside the native tree. Keep source acquisition and indexing in `tools/cloud_opsbench/`. Build in staging, verify hashes and joins, and publish atomically. Preserve the historical pilot release for reproduction.
- Verify direct adapter reads using one incident per system with no generated context directory. Compare the in-memory structure to the native JSON and text files, verify public/private boundaries, deterministic serialization and identical vocabulary across candidates. Repeat the build and compare digests.
- Profile bytes by evidence family and prompt tokens per incident and model. Record renderer and tokenizer revisions, output reservation, overhead assumptions and provenance. Report median, p95, max and overflow/unknown fractions per system. The pilot payload sizes must be remeasured for this representation.
- Exercise tools on A, B, then A again, followed by concurrent distinct incidents and concurrent attempts on the same incident. Verify schema, catalog, outputs, errors, budgets and trace isolation. Check successful calls, empty results, invalid arguments and budget exhaustion. Record transport failures and timing separately.
- Compare static policies on the same seeded workload with request-blind adaptive policies using the existing `failed.context_overflow` signal. Start with one attempt per request and a one-request sliding window. Test local-function and remote-MCP fallback in separate configurations, recovery and resume. Keep undelivered diagnoses in the scheduled-request denominator and report JRA on scored responses separately.
- In phase 2, version the crop policy and budget, select in stable round-robin order across available evidence families, retain source boundaries and report omitted bytes per family. Test exact fit, missing families and single oversized records.
- Use offline assessment and mock models for acceptance. Report incompatibilities beyond the scoped Option 3 change under the maintainer approval rule, including CLI adapter discovery, scorer registration, missing trace data or overflow handling. Provider-backed studies require explicit authorization.

## Offline pilot implementation status, 2026-12-03

This historical pilot generated blocks.json and tested the generic loader. The approved native adapter is a subsequent implementation milestone. The standalone builder, byte profiler and pilot verification are implemented under [tools/cloud_opsbench](../../../tools/cloud_opsbench/README.md). The generated ignored release is `datasets/cloud-opsbench/pilot-v1`. Both native cases are sourced from a pinned GitHub checkout. The HF index join, complete-release profiling and runtime integration are pending. The pilot verifies reproducible data assembly, source retention, generic context loading and native top-1 outcome scoring. Tool parity, process-metric parity and provider feasibility require further validation. See the tool README for reproduced sizes and integration blockers requiring Michel's decision. No shared framework changes were made.

## Native adapter implementation status, 2026-12-05

`CloudOpsBenchDatasetAdapter` now reads native snapshots through the existing DatasetPackage contract. The native builder preserves the original benchmark and process-label paths, creates opaque bindings and derives the complete vocabulary from all 754 tracked metadata files at the pinned revision. The two-case release lives at `datasets/cloud-opsbench/native-v1`. Direct validation passed with no generated context directory or blocks artifact, including native file equality, public/private boundaries, repeatable serialization and invalid-request checks. CLI discovery and tool/scorer integration remain pending. The adapter was exercised through `PYTHONPATH=src` because the existing environment resolves an installed package version. See the tool README for exact commands and byte counts; token profiling and HF reconciliation are still pending.

## Option 3 implementation status, 2026-12-05

Implemented the scoped shared-runtime change in `src/ctxbench/runtime/runtime.py`: opt-in incident propagation to local tool factories and per-request remote URL resolution in both the runtime factory and `AIRequest.params`. Existing dataset factory signatures, static URLs, URL aliases, caller parameters and operation filters are covered by regressions. Canonical artifact schemas and the rest of the framework were preserved.

The native adapter now offers request-scoped local diagnostic services backed by the pinned upstream registry, `ToolExecutor` and handlers. `ctxbench.adapters.cloud_opsbench.mcp_server` deploys one stateless Streamable HTTP service with manifest-resolved incident routes, the same backend and unknown-ID rejection before dispatch. It uses worker threads for blocking tool work. The shared runtime continues to own attempt limits and ordered traces; no incident-global counters or current-incident binding were introduced.

Acceptance results: the 102-test baseline passed again without failures or skips. Together with new runtime compatibility tests and existing AI/adaptive-contract tests, 186 tests passed. All eight native integration tests passed against the two-case release and pinned upstream checkout, including real MCP SDK/HTTP protocol calls over ASGI, A/B/A ordering, concurrent distinct cases and same-case attempts, errors/empty results, request-local budgets, trace isolation and recovery. Benchmark and adaptive request construction preserve the URL template while passing resolved addresses to client factories and provider-native OpenAI/Claude/Gemini payload builders. Native evidence verification also passed with unchanged payload sizes. No paid providers were invoked.

The sandbox blocked thread-to-event-loop wakeups, reproduced independently with `asyncio.to_thread`; the MCP integration tests passed outside it using the same Python environment. The synchronous implementation was used only for diagnosis and is not the delivered server. Reproduction commands and deployment details are in [the tool README](../../../tools/cloud_opsbench/README.md#option-3-runtime-and-multi-incident-mcp).

This milestone does not register Cloud-OpsBench in CLI discovery or planning operation surfaces, register the scorer, reconcile HF, profile the full release, prove raw/cache information equivalence or validate official trajectory metrics. Those remain separate milestones under the approval rule. Provider-native network access and complete native-provider traces were not exercised. No additional framework incompatibility required a corrective change in this implementation.

## CLI and native-v2 implementation status, 2026-12-05

The new pilot is `datasets/cloud-opsbench/native-v2`. It preserves both native snapshots, process-label paths, opaque IDs and the full vocabulary. The builder now publishes conventional task definitions and instance bindings, includes their hashes in build provenance and uses private manifest schema 2. The adapter loads these through the existing task loader and verifies them against native metadata. Missing or inconsistent task files are rejected. Schema-1 loading remains solely for historical reproduction; `native-v1` was not modified. No context conversion or blocks file was introduced.

The default registry now discovers `ctxbench/cloud-opsbench`. The shared resolver is unchanged. The adapter provides full-context and operation surfaces, with upstream-derived name validation and incident-specific executable catalogs/schemas. Local functions use the explicit `CLOUD_OPSBENCH_UPSTREAM` deployment dependency. Inline needs only the release; routed remote MCP retains Option 3 behavior. Local MCP is unsupported.

Shared changes beyond Option 3 are limited to the approved registry entry, signature-aware package validation, adaptive capability checks with selected incident IDs and service closure, and the separately approved inline instruction correction. Existing task, trial, response and adaptive artifact schemas remain unchanged. Inline prompts now include dataset instructions for all datasets that supply them, including RepoQA. Prompts without instructions remain unchanged; fresh plans follow the existing implementation fingerprint requirements.

Three mock-only definitions under `tools/cloud_opsbench/examples/` demonstrate conventional planning and separate adaptive local/remote fallback configurations. Adaptive acceptance simulates a classified inline overflow at N, selects tools only at N+1, returns to inline after success and resumes an interrupted run without repeating completed attempts. It preserves one attempt per request and retains failed delivery in the request denominator. Remote factory tests complement, rather than replace, the real MCP SDK/HTTP ASGI pilot tests. No real providers, paid judges or diagnostic quality claims are involved.

Commands, regression coverage and publication prerequisites are documented in [the tool README](../../../tools/cloud_opsbench/README.md#native-v2-cli-integration).

Acceptance: 481 expanded offline regressions (including the original 102 and 186-test references), eight new CLI/adaptive integrations and the eight existing pilot integrations passed. No final failures or skips. The HTTP test timed out in the sandbox and passed outside it, as at the previous milestone. The increment adds 32 tests. Both native release verifications passed; rebuilding native-v2 twice yielded identical digests and native-v1 remained unchanged. Benchmark trial rows and adaptive planning contracts for Lattes and RepoQA were also compared against archived `c398c2b` source and remained identical. No real providers or dependency changes were involved.

A subsequent dataset-side `check_framework_pilot.py` now exposes public-API smoke checks with persistent, CLI-inspectable artifacts. It runs inline mock generation and static adaptive execution, checks idempotent reexecution, and optionally checks native alerts and tool planning with the pinned upstream checkout. It does not change the framework or claim diagnostic quality, adaptive tool fallback execution or HTTP transport coverage. Those remain the responsibility of the existing integration tests. See the tool README for commands and explicit coverage boundaries.

Remaining milestones:

- Profile complete rendered prompts per model, including instructions, chat/tool overhead and output reservation; distinguish predicted overflow from observed provider failures.
- Audit raw/cache information differences and establish official trajectory-metric parity and trace completeness.
- Compare static and adaptive policies on the same seeded workload, with offline acceptance first; provider-backed studies require explicit authorization.
- Keep budgeted/cropped inline context in phase 2 under a versioned selection policy.

## Approved outcome scoring and comparison extension

The maintainer approved native CA/FA/JRA evaluation and opt-in shared `metrics` and
`export` comparison outputs in the implementation session following commit 021dfe0.
The scope includes the deterministic registry entry, dataset-owned metric descriptors,
JRA primary-quality normalization and a shared derived comparison over scheduled
benchmark trials or adaptive requests. Canonical artifacts and published datasets
retain their contracts. The scorer imports the pinned official implementation in
an isolated subprocess and checks oracle/process-label equality.

See [native outcome scoring and optional comparison](../../../tools/cloud_opsbench/README.md#native-outcome-scoring-and-optional-comparison)
for commands, denominator definitions, failure handling and latency interpretation.
Native scoring and comparisons extend the earlier milestones whose scorer-registration
items were pending. The full-release reconciliation and trajectory-scoring milestones
remain outstanding.

Offline validation for this extension: 496 regression tests passed with the upstream
variable absent, 16 native CLI/MCP integrations passed with the explicit pinned
checkout, 11 scorer/comparison tests passed and four smoke tests passed. No failures
or skips occurred in these completed suites. Installed CLI validation evaluated two
benchmark responses and four adaptive deliveries, preserved existing evaluations on
resume and produced identical benchmark comparison CSVs through metrics and export.
Native-v2 integrity verification passed. Targeted historical primary-quality and
standard export mappings were compared directly against commit 021dfe0 and matched.
These checks use mocks and controlled answers. They establish integration behavior.


## Comparable duration indicators

The authorized follow-up to 9437851 fixes optional comparison timing semantics.
`generationDurationMs` now uses the runtime generation duration across all attempts
in both workflows. `requestDurationMs` is unavailable for benchmark because its
attempt clocks do not measure the complete adaptive request lifecycle. Interrupted
adaptive request clocks are also unavailable. The CSVs retain per-indicator
provenance and known counts, sums and means. This changes derived comparison tables
only. Regenerate them from existing canonical artifacts. Native datasets, execution
instrumentation, canonical schemas and standard Lattes/RepoQA reports are preserved.
See the tool README for indicator definitions and manual checks.

Validation of the duration correction: 507 offline regressions (including 11 new
comparison-duration checks) and 27 upstream-backed Cloud-OpsBench tests passed,
with no failures or skips. Installed CLI metrics/export generated byte-identical
request and aggregate CSVs for two benchmark responses and four adaptive deliveries.
No providers were invoked. No new instrumentation or canonical schema changes were
needed.

## Complete-release reconciliation

Approved after bb8a229. The native full-release path now reconciles the 754-case
HF index at 6318b7dc500447628d4f4987c0a1685e36ff4b3f (distribution v1.0.1) with
GitHub 0a9faaa95371e5272c936908010bf257e455d776. The release uses the existing
schema-2 native layout and stable opaque identifiers. Private provenance records
both pins, administrative file hashes, the ordered selection, reconciliation and
builder/helper hashes. Canonical framework schemas retain their contracts.

Native construction validates all selected files against HF and all oracles against
process labels. Full package validation runs in staging before atomic publication.
The complete native tree includes a tracked .DS_Store sidecar outside case folders;
preserving it resolves a file-inventory difference in the original per-case copier.
It remains outside public evidence. Golden trajectory paths are reconciled, with
content verification deferred to the trajectory milestone.

Commands and historical-pilot reproduction details are in the tool README's
[complete native release section](../../../tools/cloud_opsbench/README.md#reconciled-complete-native-release).
Full prompt profiling and raw/cache auditing remain the next research preparation
steps before provider-backed comparisons.


Complete release published locally at `datasets/cloud-opsbench/native-full-v1`
after validation in staging. Both independent builds produced digest
`2ef98e7e9e88baf7f5da3589f81dde30802131bb69f1f9b9e95b3451005fb861` with
25,608 files. All 754 public contexts loaded successfully; all native hashes,
indexed metadata fields (including fault taxonomy) and oracle/label joins passed.
Acceptance included 515 offline regressions and 31 native integrations with explicit
upstream, with no failures or skips. Native-v1 and native-v2 retained their historical
digests. Source acquisition materialized the pinned checkout, and no providers were
called. Release data stays ignored by Git.

## Offline initial-input byte profile

The native profiler now lives in tools and captures the normal runtime's initial
inline and local-function model inputs with a capture-only model. The full release
produced 1,508 records for 754 incidents. Inline median/p95/max were 1.059/13.743/24.801
MB, versus initial local-function sizes of 11.6–14.0 KB. Strong system/category
variation motivates offline stratification and seeded natural-mixture workloads.

Token feasibility remains pending tokenizer/model/framing/output-budget choices.
The initial run reported bytes and explicitly unavailable tokens. A subsequent extension adds explicit tiktoken encoding counts and a separately labeled bytes/4 estimate. Remote
provider-native serialization and complete investigation costs remain unprofiled.
The profile has no connection to adaptive runtime decisions. Policy selection remains
request-blind and can use only permitted environment state and historical observations.
See the tool README for reproduction and workload suggestions.

Acceptance: 518 offline regressions passed with no skips. Three new profiler tests
verify normal-runtime inline rendering, tool discovery/service closure without tool
invocation, deterministic artifacts and output isolation from datasets. The complete
profile is stored locally under outputs/cloud-opsbench/native-full-v1-prompts and
references dataset digest 2ef98e7e9e88baf7f5da3589f81dde30802131bb69f1f9b9e95b3451005fb861.
No model providers were invoked.


The development environment now declares tiktoken in the existing dev extra, resolved
by uv.lock and consumed by the flake's uv2nix environment. The optional profiler accepts
an explicit encoding. Counted content tokens have derived provenance, while the byte
heuristic remains estimated. Model/provider feasibility and request-blind policy
semantics retain their existing interpretation.

The subsequent full o200k_base run produced 1,508 initial input profiles. Inline
content-token median/p95/max were approximately 331k/4.732M/8.696M. Byte division
by four underestimated inline token counts in 750 of 754 cases, with a median
relative error of -19.78% and largest underestimate of 35.04%. The estimate is
retained with estimated provenance. The encoding remains an explicit reference
choice pending study model selection. Validation passed 519 offline tests and
verified the updated uv2nix environment and lock consistency.

## Approved common canonical evidence implementation

Michel authorized Option 1 in this session: derive a common public evidence corpus
from the pinned upstream Suite conversion and use it for inline, local functions
and remote MCP. This supersedes the native-only storage decision for a new release
family. Native releases retain their historical interpretation.

The new private manifest marker is `evidenceMode: suite-canonical-v1` within manifest
schema 2. The dataset versions are `suite-canonical-pilot-v1` and
`suite-canonical-full-v1`. Canonical files map public relative paths to UTF-8 text.
Compressed logs are decoded, source case identifiers become opaque instance IDs,
and public alerts omitted by the upstream converter are retained as `alerts.json`.
Private native metadata and milestone labels support existing task binding and
outcome scoring. They remain outside the canonical corpus.

The first implementation exposes `ListEvidence` and `ReadEvidence` with pagination
through one backend shared by local functions and routed MCP. Inline serializes
the entire same corpus. This explicitly selects generic retrieval operations for
complete access; the specialized Suite tools are not the delivered catalog. Missing
paths return `not_captured`. Public schemas and tool descriptions define page limits.

Acceptance requires upstream conversion verification, complete reconstruction of
all canonical files through local pagination, HTTP MCP parity, normal runtime and
CLI planning checks, and regressions for native packages. Official trajectory
metrics require a separate validation because the operation vocabulary changes.
The guarantee concerns access to the canonical corpus. Conversion fidelity to all
native source semantics and diagnoses must be interpreted with the converter's
recorded omissions and transformations.

Option 1 acceptance published both canonical releases. Full conversion verified all
754 incidents and complete paginated retrieval of 86,074 files. The common corpus
provides identical evidence access through inline and local functions, with MCP
parity tested through the real HTTP SDK. The catalog is the two generic retrieval
operations described above. Twelve unsupported Kubernetes commands with `-l <none>`
across three incidents remain recorded conversion omissions. Complete native
semantic preservation and diagnostic quality relative to the native benchmark are
unverified. The tool README records digests, checks and reproduction commands.

## Canonical diagnostic surfaces delivered

Implemented the authorized diagnostic/evidence separation over the canonical public
map. Local functions and MCP share handlers; the mixed diagnostic catalog has eight
operations, with two source operations in the Boutique-only example. Full context
remains the inline surface. Server routes enforce each named surface for discovery
and calls; the original native endpoint and releases remain compatible.

The maintainer approved the canonical log projection: last 50 timestamped records
and separately last 50 untimed lines per current/previous/proxy source. Native order
cannot be reconstructed. GetErrorLogs summaries and GetClusterConfiguration were
not preserved and are excluded, without fabricated replacements.

Acceptance: 151 offline tests passed, including native scoring/tools, SDK/ASGI
isolation and parity, runtime/adaptive execution, provider payload URLs and installed
CLI planning. Full deterministic verification covered 754 incidents and 402,591 calls;
all 86,074 evidence files were reconstructed. Diagnostic verification includes 7,692
sampled Kubernetes outputs, 449,319/8,685,670 timestamped log records and
296,157/584,150 untimed canonical lines. Other implemented families were exhaustively
checked, including 20,900 code files through the optional Boutique extension.

Artifacts: `outputs/cloud-opsbench/surfaces-pilot-v2`, `surfaces-full-v2` and
`surfaces-validation-v1`. The release digest is unchanged. See the
[contract matrix and detailed report](../../../tools/cloud_opsbench/CANONICAL_SURFACES.md).
Native provider networking, arbitrary native-provider subfilters, diagnostic quality
and official trajectory metrics remain unverified. Existing CA/FA/JRA still score
final answers. No real model calls, release changes, dependencies or commits occurred.

## Canonical v2 delivery

The v2 builder preserves original log text, source order and timestamp prefixes,
removes transformed log duplicates, and exports allowlisted error-summary and
cluster-configuration captures. A public contract file supplies namespace and
permitted services. Runtime handlers use no private native cache or oracle.

The three v2 operations return native observation text, with exact comparison
against the pinned executor. Strict adapter schemas retain an explicit difference
for malformed/extra arguments. V1 behavior remains available by its manifest marker.
Named MCP routes and examples support both versions; generic workflow schemas and
CA/FA/JRA are unchanged. The complete conversion requires a passed pilot report
matching current source/implementation hashes. See the
[v2 runbook](../../../tools/cloud_opsbench/CANONICAL-V2-RUNBOOK.md) for commands and
acceptance boundaries.

The complete release is published locally at
`datasets/cloud-opsbench/suite-canonical-full-v2`. Independent verification passed
for all 754 incidents: original log bytes were preserved, 18,246 GetRecentLogs,
18,246 GetErrorLogs and 754 GetClusterConfiguration observations matched the pinned
executor exactly, 3,016 strict-schema checks passed, and 71,572 evidence files were
fully reconstructed. Build and verification took 594.53 s and 147.05 s respectively
(measured). The release digest is
`84f969366c1f674bd840cfbace5fe91e619ec603865e823d586bf9f3001d6257`.
Native source and canonical v1 digests remain unchanged.

Acceptance artifacts are `outputs/cloud-opsbench/canonical-v2-full-parity.json`
and `outputs/cloud-opsbench/canonical-v2-full-validation/`. The prior pilot suite
passed 115 tests without failures or skips, including MCP SDK/ASGI and runtime
integration. Full-population parity uses local functions; it does not extend MCP
transport coverage to every incident. Dataset and generated reports remain ignored
by Git. No providers were invoked.

Remaining study preparation: profile complete v2 prompts for the selected model and
output budget; prepare full-release seeded experiment definitions (the examples
still target the mock pilot); compare static/adaptive policies; validate provider
networking and trace completeness; establish official trajectory-metric parity.
The verified query set for the three v2 operations does not establish equivalence
of the entire native environment. Budgeted inline remains phase 2.

## Canonical v2 profiling and small real-pilot preparation

The offline profiler now separates inline/full, local-function/diagnostic and
local-function/evidence for canonical releases. It measures actual runtime-rendered
initial content and derives reference encoding counts. Profile schema 2 records the
surface and canonical UTF-8 family bytes; provider framing and total investigation
usage remain unavailable offline. Native profiling remains supported.

The [real-pilot guide](../../../tools/cloud_opsbench/CANONICAL-V2-REAL-PILOT.md)
defines two incidents selected by smallest initial prompt per system, six tool trials plus one eligible Boutique inline trial,
GPT-5.4 nano, bounded tool steps, deterministic scoring and explicit readiness
criteria. Selection excludes fault labels and does not claim representativeness.
Provider execution and real diagnostic quality remain pending.
