# Sprints

Development history, one folder per major effort. Folders have semantic names; dates are recorded
here and in each sprint README. After a sprint closes, only its README status changes. Current
behaviour is documented in [`../guide/`](../guide/) and current design in
[`../architecture/`](../architecture/).

| Sprint | Dates | Status | Outcome | ADRs |
|---|---|---|---|---|
| [metrics-command](metrics-command/) | 2026-08-09 | closed | Artifact-only `metrics` command with five metric dimensions. | — |
| [evolution-plan](evolution-plan/) | 2026-10-13 | closed | Long-range evolution plan for LLMContextBench; superseded by the v1 refactor and the adaptive framework. | — |
| [runtime-extraction](runtime-extraction/) | 2026-10-13 – 2026-11-12 | closed | Shared runtime extracted from the historical execution path. | — |
| [v1-refactor](v1-refactor/) | 2026-10-23 – 2026-11-12 | closed | `llmctxbench` v1 command model and artifact contracts; superseded for adaptive work by the adaptive-framework sprint. | — |
| [adaptive-framework](adaptive-framework/) | 2026-11-12 – | in progress | Adaptive workflow, request-blind policies, signals, disturbances, workload builder, Python API, metrics and goals. | [0001](../architecture/decisions/0001-request-blind-policies.md)–[0006](../architecture/decisions/0006-workflow-protocol-registry.md) |
| [cloud-opsbench](cloud-opsbench/) | 2026-12-03 – | in progress | Native dataset pilot and incident-scoped provisioning; CLI and evaluation integration pending. | — |
| [workflow-usability](workflow-usability/) | Proposed 2026-12-11 | future | Simplify definitions, environment setup, phase checks and directory-based CLI inputs. | — |
