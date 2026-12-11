# Deploy the Cloud-OpsBench MCP server to Cloud Run

This guide covers building and deploying the private MCP server, checking it without
an LLM, running the benchmark from a fish shell, exporting results, generating
metrics, inspecting logs, and removing resources created for the run. It does not
run trials or change Cloud resources automatically.

The commands use `fish` syntax. The server stays private behind Cloud Run IAM;
do not make it public to work around authentication. Builds, deploys, model calls,
and deletion can incur costs.

## Configuration

Set these values in the fish session that will run the benchmark. The API key and
Cloud Run ID token must stay in the environment only; do not put credentials in
experiment files, command arguments, output artifacts, or logs.

| Variable/property | Example | Purpose |
| --- | --- | --- |
| `PROJECT_ID` | `llmctxbench` | Google Cloud project |
| `REGION` | `us-central1` | Cloud Build, Artifact Registry, and Cloud Run region |
| `REPOSITORY` | `cloudopsbench-rerun` | Docker repository in Artifact Registry |
| `SERVICE` | `cloudops-mcp` | Cloud Run service name |
| `IMAGE_TAG` | `rerun-20261211-02` | Unique tag; use a new tag for each build |
| `IMAGE` | Derived below | Full Artifact Registry image reference |
| `SERVICE_URL` | Cloud Run service URL | ID-token audience and base MCP URL |
| `INVOKER_MEMBER` | `user:operator@example.org` | Principal authorized to invoke the private service |
| `INSTANCE_ID` | Incident ID from the experiment | Incident used by the MCP smoke check |
| `EXPERIMENT` | `outputs/cloud-opsbench/inline-client-provider-pilot/experiment-cloud-run.json` | Benchmark definition |
| `RUN_DIR` | `/tmp/cloudops-test` | Planned trials and run artifacts |
| `CLOUD_OPSBENCH_AUTHORIZATION` | Temporary ID token | Runtime MCP authentication; raw token, without `Bearer ` |
| `OPENAI_API_KEY` | Secret from an approved secret store | OpenAI model access for execute/eval when required |

The Dockerfile pins Python and uv images by digest, installs locked production
dependencies, includes the full canonical dataset, and listens on port 8080.
Cloud Run defaults in the commands below are 2 CPU, 4 GiB, concurrency 1, min 0,
max 1, and a 300-second request timeout. These are pilot settings, not measured
capacity recommendations. The source upload is about 3.6 GiB and may take time.

## 1. Prepare the host and check the target

Run from the repository root. The root `.gcloudignore` allowlists source, project
and lock files, the Cloud Run Dockerfile/build configuration, and the canonical
dataset. It excludes credentials, caches, `.git`, outputs, and other datasets.

```fish
cd /home/michel/repos/doutorado/llmcontextbench
set -gx PROJECT_ID llmctxbench
set -gx REGION us-central1
set -gx REPOSITORY cloudopsbench-rerun
set -gx SERVICE cloudops-mcp
set -gx IMAGE_TAG rerun-20261211-02
set -gx IMAGE (printf '%s-docker.pkg.dev/%s/%s/%s:%s' "$REGION" "$PROJECT_ID" "$REPOSITORY" "$SERVICE" "$IMAGE_TAG")
set -gx EXPERIMENT outputs/cloud-opsbench/inline-client-provider-pilot/experiment-cloud-run.json
set -gx RUN_DIR /tmp/cloudops-test-rerun
```

Check the active account, project, upload selection, and existing resources before
creating anything:

```fish
gcloud auth list
gcloud projects describe "$PROJECT_ID"
gcloud meta list-files-for-upload
gcloud run services list --project="$PROJECT_ID" --region="$REGION"
gcloud artifacts repositories list --project="$PROJECT_ID" --location="$REGION"
```

Enable Cloud Build, Artifact Registry, and Cloud Run APIs only if needed and
authorized. The build identity needs permission to publish to the selected
repository. Prefer a dedicated repository for this run. Create it only if it does
not already exist and its name/location are confirmed:

```fish
gcloud artifacts repositories create "$REPOSITORY" \
  --repository-format=docker --location="$REGION" --project="$PROJECT_ID" \
  --description='Cloud-OpsBench MCP rerun image'
```

## 2. Build and publish the image

This uploads the allowlisted context and runs the checked-in Cloud Build
configuration. It publishes the image but does not create or update the Cloud Run
service. Record the build ID printed by the command.

```fish
gcloud builds submit . \
  --project="$PROJECT_ID" --region="$REGION" \
  --config=tools/cloud_opsbench/cloud_run/cloudbuild.yaml \
  --substitutions="_IMAGE=$IMAGE" --timeout=3600s
```

To inspect a build without uploading the dataset again:

```fish
gcloud builds describe BUILD_ID --project="$PROJECT_ID" --region="$REGION"
gcloud builds log BUILD_ID --project="$PROJECT_ID" --region="$REGION"
gcloud artifacts docker images describe "$IMAGE" \
  --project="$PROJECT_ID" --format='value(image_summary.digest)'
```

If the build fails, inspect the first Docker-step error before rebuilding. Aborting
the local terminal does not prove that the remote build was cancelled; query its
build ID.

## 3. Deploy the private service

This creates the service if absent or deploys a new revision if it exists. Check
the project, region, and service name before running it.

```fish
gcloud run deploy "$SERVICE" --image="$IMAGE" \
  --project="$PROJECT_ID" --region="$REGION" \
  --no-allow-unauthenticated --ingress=all \
  --cpu=2 --memory=4Gi --concurrency=1 \
  --min=0 --max=1 --timeout=300
```

Grant `roles/run.invoker` only to the identity that needs to call this service:

```fish
set -gx INVOKER_MEMBER user:OPERATOR_EMAIL
gcloud run services add-iam-policy-binding "$SERVICE" \
  --project="$PROJECT_ID" --region="$REGION" \
  --member="$INVOKER_MEMBER" --role=roles/run.invoker
```

Read the service URL and deployed revision/image. Keep a deployment record outside
`outputs/` with project, region, service, URL, revision, image digest/tag, build
ID, repository, and whether the repository was created for this run. Never record
tokens.

```fish
gcloud run services describe "$SERVICE" \
  --project="$PROJECT_ID" --region="$REGION" \
  --format='yaml(status.url,status.latestReadyRevisionName,spec.template.spec.containers[0].image,spec.template.spec.serviceAccountName)'
set -gx SERVICE_URL (gcloud run services describe "$SERVICE" \
  --project="$PROJECT_ID" --region="$REGION" --format='value(status.url)')
```

Use this exact service URL as the ID-token audience and use the same URL/revision
for `remote-client` and `remote-provider`.

## 4. Authenticate and run an MCP smoke check

Cloud Run ID tokens typically last about one hour. Generate a fresh token shortly
before each smoke check and trial batch. The smoke script tests MCP initialize,
`tools/list`, and `GetAlerts` without calling an LLM. It adds the `Bearer ` scheme
itself.

```fish
set -gx INSTANCE_ID INCIDENT_ID_FROM_EXPERIMENT
set -gx CLOUD_OPSBENCH_AUTHORIZATION (gcloud auth print-identity-token --audiences="$SERVICE_URL")
python3 tools/cloud_opsbench/cloud_run/smoke.py --url "$SERVICE_URL" --instance "$INSTANCE_ID"
```

Do not proceed to paid model calls unless the smoke check succeeds. An HTTP 401 or
403 points to token/audience/IAM configuration; a protocol or server error should
be investigated in the Cloud Run logs.

## 5. Plan and execute benchmark workloads

Configure the MCP authorization header in the experiment definition with the
Bearer scheme. The value must be:

```json
"Authorization": "Bearer ${CLOUD_OPSBENCH_AUTHORIZATION}"
```

The environment variable contains the raw ID token, without `Bearer `. This
prefix is required for the benchmark's `remote-client` HTTP calls. In contrast,
the smoke script adds it automatically. Keep the placeholder in the definition;
never paste the token into the JSON file. Also make the provider key available to
the process using the approved secret mechanism. In fish, a hidden prompt can
place a key in the current shell without echoing it:

```fish
read -s -P 'OpenAI API key: ' OPENAI_API_KEY
and set -gx OPENAI_API_KEY "$OPENAI_API_KEY"
```

Plan to a new or empty output directory. The plan stores configuration and
placeholders, not secret values. Review the resolved URL and authorization scheme
before running trials:

```fish
llmctxbench plan "$EXPERIMENT" --output "$RUN_DIR" --progress
rg -n 'server_url|Authorization|mcpOrchestration' "$RUN_DIR/resolved.json"
```

The authorization line in `resolved.json` should still contain the placeholder
and the `Bearer ` prefix. Generate a fresh ID token immediately before execution;
execute inherits the token and model key from the current fish session:

```fish
set -gx CLOUD_OPSBENCH_AUTHORIZATION (gcloud auth print-identity-token --audiences="$SERVICE_URL")
llmctxbench execute "$RUN_DIR/trials.jsonl" --progress
set -e CLOUD_OPSBENCH_AUTHORIZATION
```

Execution can make billable model calls. The ID token is not renewed during a
trial. For a long workload, run manageable batches and refresh the token before
each batch. Do not edit `trials.jsonl` after planning; if the experiment definition
changes, plan a fresh run directory.

## 6. Evaluate, export, and generate metrics

Evaluate the responses with the scorer/judges declared by the experiment. This
may call paid judges if the definition includes them; the Cloud-OpsBench pilot
uses its deterministic scorer.

```fish
llmctxbench eval "$RUN_DIR/responses.jsonl"
llmctxbench status "$RUN_DIR"
llmctxbench export "$RUN_DIR/evals.jsonl" --to csv --output "$RUN_DIR/results.csv"
llmctxbench metrics "$RUN_DIR"
```

The export combines each response with available evaluation results. Metrics are
written under `$RUN_DIR/metrics/`, grouped by dataset and configuration by
default, so the strategy arms can be compared. If metrics already exist, add
`--force` to replace them. These commands read local artifacts and do not call a
model. Keep the run directory as the provenance bundle (`manifest.json`,
`resolved.json`, `trials.jsonl`, `responses.jsonl`, `evals.jsonl`, traces, CSV, and
metrics).

Remove credentials from the shell after the workload is complete:

```fish
set -e CLOUD_OPSBENCH_AUTHORIZATION
set -e OPENAI_API_KEY
```

## 7. Inspect Cloud Run logs

Use UTC timestamps that cover the trial window. Filter by the deployed service and
region, not only by a specific HTTP status:

```fish
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="cloudops-mcp" AND resource.labels.location="us-central1" AND timestamp>="START_UTC" AND timestamp<="END_UTC"' \
  --project="$PROJECT_ID" --limit=200
```

## 8. Remove resources created for this run

Confirm the deployment record identifies the service, image, and repository as
belonging exclusively to this run. Cloud Run service deletion is destructive and
prompts for confirmation; review the target before accepting:

```fish
gcloud run services delete "$SERVICE" --project="$PROJECT_ID" --region="$REGION"
```

Delete only the unique image/tag created for this run:

```fish
gcloud artifacts docker images delete "$IMAGE" \
  --project="$PROJECT_ID" --delete-tags
```

Delete the repository only if it was created exclusively for this run and is
empty after image removal:

```fish
gcloud artifacts repositories delete "$REPOSITORY" \
  --location="$REGION" --project="$PROJECT_ID"
```

Do not delete a project, shared repository/bucket, dataset, benchmark outputs,
enabled APIs, or shared identities/bindings. Cloud Build staging objects and logs
may have separate retention and costs. Remove a service account or IAM binding
only after confirming it was created exclusively for this deployment and is not
used elsewhere.

The legacy URL `https://cloudops-mcp-zprdfxmanq-uc.a.run.app` was not found in the
project/region previously checked. Do not adopt or delete a service based only on
that URL; use the URL returned by `gcloud run services describe` for the verified
project and region.
