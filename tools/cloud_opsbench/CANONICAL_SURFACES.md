# Canonical diagnostic contract

Contract review: upstream 0a9faaa95371e5272c936908010bf257e455d776,
`agents/cloudops_agent/tools/{cloudops,snapshot}.py` and
`suite/sources/cloudopsbench/{convert_case,tool_api}.py`.
Handlers receive only the public path-to-text map. Evidence provenance strings
mentioning tool_cache are retained public conversion records, never cache reads.

| Operation | Public arguments | Native result/error | Canonical source and transformation | Availability / limits |
|---|---|---|---|---|
| GetAlerts | none | cached object or default message | alerts.json decoded verbatim | Both systems; public alerts replace cache defaults |
| GetResources | resource_type; namespace, name, show_labels, output_wide, label_selector, output_yaml optional | captured table/YAML or lookup error; category selects V1/V2 | kubernetes.json command tuple; exact captured view | Both; no private category selection; unavailable query is not_captured |
| DescribeResource | resource_type, name; namespace optional | captured description or lookup error | kubernetes.json exact describe tuple | Both |
| GetAppYAML | app_name | concatenated YAML or error | manifests.json public evidence argument joins manifests/* | Both; deduplicated manifests can lose alternative application associations |
| GetRecentLogs | namespace, service_name (no lines) | 50 records per current/previous/proxy source | logs.jsonl and untimed_logs/* | Conversion loses native order and some timestamp prefixes; projection requires explicit decision |
| GetErrorLogs | namespace, service_name | cached grouped summary or no-errors message | summary not preserved | Excluded; no inferred grouping |
| CheckServiceConnectivity | namespace, service_name, port | recorded stdout; missing key incorrectly reports failure | probes.json exact tuple, retaining stdout and recorded status | Both; missing tuple is not_captured, recorded failure is failed |
| GetServiceDependencies | service_name | formatted cached upstream/downstream | topology.json incident edges touching service | Both; no edges is empty within captured graph, not proof of no dependencies |
| CheckNodeServiceStatus | node_name, service_name | cached systemctl stdout or error | units.json exact node/unit | Both; no synthesized status |
| ListCodeFiles | app_name | file inventory or error | enumerate code/app_name/* | Only incidents with public code paths |
| GetSourceCode | app_name, file_path | source text or error | exact code path, preserving canonical text | Only incidents with public code paths |
| GetClusterConfiguration | none | cached configuration object or error | converter retains only derived node membership in metrics | Excluded; original configuration not preserved |

Diagnostic results are JSON envelopes with `status`, `sources` and operation-specific
values. Invalid arguments and excluded operations are tool errors. Missing captures
are ordinary `not_captured` observations; empty captured values are `empty`.
These are adapted contracts, not byte-for-byte native parity. Generic evidence
pagination and native releases retain their existing contracts.

## Surfaces and server boundaries

The primary mixed-system `diagnostic` surface contains GetAlerts, GetResources,
DescribeResource, GetAppYAML, GetRecentLogs, CheckServiceConnectivity,
GetServiceDependencies and CheckNodeServiceStatus. `full` is full_context for
inline; the alternative `evidence` surface contains ListEvidence and ReadEvidence.
There is no implicit surface selection. All examples declare their surface.

`canonical-benchmark.json` and `canonical-adaptive-{local,remote}.json` use the
common diagnostic set. The two `canonical-adaptive-*-evidence.json` alternatives
use generic retrieval. `canonical-benchmark-boutique.json` adds ListCodeFiles and
GetSourceCode to its explicitly declared diagnostic surface and scopes the workload
to Boutique. Availability of code operations comes only from public `code/` paths.

MCP routes enforce discovery AND invocation independently of client behavior:

- `/incidents/{instance_id}/surfaces/diagnostic/mcp`: the common eight operations.
- `/incidents/{instance_id}/surfaces/diagnostic-code/mcp`: those eight plus source
  listing/reading; requires an incident with code evidence.
- `/incidents/{instance_id}/surfaces/evidence/mcp`: the two generic operations.

The original `/incidents/{instance_id}/mcp` remains an unrestricted catalog endpoint
for compatibility. Do not use it to enforce an experimental surface. Native releases
continue to use their original endpoint and upstream handlers. Named canonical
routes reject native releases. A diagnostic-code catalog on an incident without
code fails the existing allowed_operations validation; it does not silently fall
back. Adaptive planning validates incident catalogs. Benchmark planning validates
the union; unavailable incident operations are rejected when opening its local
service. Keep mixed workloads on the common set.

The normal MCPRuntime filters discovery and rejects excluded calls. Provider-native
paths bypass that client: the current OpenAI/Claude adapters accept `allowed_tools`,
not the runtime's `allowed_operations`; Gemini has a different native payload.
Tests establish URL serialization, not live provider enforcement. Named server
routes therefore enforce the declared example surfaces for every client. An
arbitrary narrower surface on a wider named endpoint is NOT guaranteed for
provider-native integrations. Supporting that universally requires a separately
reviewed shared-framework change; no such change is included here. External DNS,
TLS, authentication and provider reachability require deployment validation.

## Approved log projection and other differences

The maintainer explicitly approved `canonical-last-50-per-source-and-time-class-v1`:
for current, previous and istio-proxy sources, return the last 50 timestamped records
in canonical order and separately the last 50 untimed lines. There is no `lines`
argument. Timestamp strings and canonical bodies are retained. The converter sorts
by timestamp, strips some timestamp prefixes and separates untimed records; original
ordering and exact native output cannot be recovered. Untimed coverage counts
**canonical lines**, not reconstructed original records. Missing sources are
not_captured; the converter does not preserve an inventory of empty native sources.

Kubernetes lookup normalizes public resource aliases, uses the public case namespace
for namespaced resources and an empty namespace for cluster-scoped resources. Exact
captured table/wide/labels/YAML views are replayed; YAML can additionally select
matching public manifests if the exact command is absent. Views are mutually
exclusive. This implementation does not synthesize new table joins or selector
results when the exact query is absent. GetAppYAML selects using the converter's
public evidence argument association. Deduplication can lose alternative app
associations; no private cache is consulted to recover them.

Probe results retain every matching record with its own succeeded/failed/unknown
status and original stdout. The envelope `ok` means capture found, not connection
success. Absent query is not_captured, unlike the native fallback `Connection failed`.
Topology returns captured directed edges, not a newly inferred complete dependency
graph. No cluster summary or error grouping is synthesized. Generic retrieval can
also reach metrics, case metadata and full log history that diagnostic omits.

## Interpretation

Declare surface and operation list in every experiment/result. CA/FA/JRA continue
to evaluate the final diagnosis with the existing scorer. Official trajectory metrics
are unvalidated for these adapted handlers and must not be reported as official
scores. Tool schemas, JSON envelopes, source attribution, truncation and pagination
change token cost, latency and reachable evidence under a fixed tool budget. MCP
reloads the incident map per call, while local service parsing can be reused within
an attempt: latency includes that implementation difference. These checks establish
content access and transport behavior, not diagnostic sufficiency or model quality.

## Verification results (2026-12-07)

Accepted reports: `outputs/cloud-opsbench/surfaces-pilot-v2/summary.json` (2 incidents,
296 files, 924 calls) and `outputs/cloud-opsbench/surfaces-full-v2/summary.json`
(754 incidents, 86,074 files, 402,591 calls). Each directory also has incident-level
counts, source hashes, catalog, sampling parameters and release/repository revision.
The earlier surfaces v1 runs predate exact YAML command replay and are superseded.
The release digest remains
`592553187cf4cf912e40a29fab37750e93f292c016539743e30764e3bdbc4c5c`.

| Family | Canonical denominator | Diagnostic content verified |
|---|---:|---:|
| Alerts | 754 files | 754 complete objects |
| Probe records | 15,211 | 15,211 |
| Unit records | 9,802 | 9,802 |
| Manifests | 40,870 files | 40,870 complete texts |
| Topology | 31,302 edges | 31,302 |
| Code (Boutique extension only) | 20,900 files | 20,900 complete texts |
| Kubernetes | 530,461 records | 7,692 sampled exact outputs |
| Timestamped logs | 8,685,670 records | 449,319 records in the bounded projection |
| Untimed logs | 584,150 canonical lines | 296,157 lines in the bounded projection |

Evidence reconstruction is exhaustive: 86,074/86,074 files, including metric and
case files with no diagnostic operation. Diagnostic probes, units, manifests, edges,
alerts and optional code are exhaustively compared to their public source records.
All captured log services are checked against independent stream grouping and the
approved truncation rule. This does not recover the remaining history.

Kubernetes arguments are sampled as the first three sorted captured tuples per
operation AND view per incident. 522,769 records remain unverified by invocation.
Schema/tuple inspection finds 530,449 representable records; this is a **derived
representability count**, not exhaustive behavioral coverage. The remaining 12
have literal selector `<none>` in three incidents, rejected by the simple key=value
schema. These public canonical records retain cache-origin shell syntax errors.
They are distinct from the twelve raw-command outputs omitted during conversion,
although they describe the same unsupported queries. Evidence can read the retained
records. No dataset edits were made to improve these counts.

151 offline tests passed with no skips in the final combined suite. The JUnit report
and validation metadata are in `outputs/cloud-opsbench/surfaces-validation-v1/`.
Tests cover native handlers/scoring, canonical content, invalid/absent queries,
server/client filters, concurrent A/B/A SDK calls for all three named MCP routes,
normal adaptive execution via SDK/ASGI, benchmark/adaptive plans through the
installed CLI, and provider-native URL serialization. MCP tests require execution
outside this environment's sandbox due to its thread/event-loop blockage. ASGI
transport substitutes for the network; no external provider endpoint was contacted.

Reproduce with fresh output directories:

```sh
PYTHONPATH=src .venv/bin/python tools/cloud_opsbench/verify_canonical_surfaces.py \
  --dataset-root datasets/cloud-opsbench/suite-canonical-pilot-v1 \
  --output outputs/cloud-opsbench/surfaces-pilot-new
PYTHONPATH=src .venv/bin/python tools/cloud_opsbench/verify_canonical_surfaces.py \
  --dataset-root datasets/cloud-opsbench/suite-canonical-full-v1 \
  --output outputs/cloud-opsbench/surfaces-full-new --sample-limit 3
CLOUD_OPSBENCH_UPSTREAM=/tmp/cloud-opsbench-upstream PYTHONPATH=src \
  timeout 180 .venv/bin/python -m pytest -q \
  tests/test_cloud_opsbench.py tests/test_cloud_opsbench_package.py \
  tests/test_cloud_opsbench_evaluation.py tests/test_cloud_opsbench_cli.py \
  tests/test_cloud_opsbench_audit.py tests/test_cloud_opsbench_canonical.py \
  tests/test_cloud_opsbench_surfaces.py tests/test_runtime_instance_scope.py \
  tests/test_ai.py tests/test_mcp_operation_errors.py
```

No dependencies, lockfiles, shared framework schemas or releases were changed.
No paid providers or commits were used. Model quality, full native parity, trajectory
validity and live provider networking remain outside these offline conclusions.
