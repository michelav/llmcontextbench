# Runbook: llmctxbench adaptativo com Cloud-OpsBench

Este é o ponto de entrada operacional do pacote. Execute os comandos a partir da raiz do
repositório. Escolha Bash ou Fish e mantenha o mesmo shell durante o roteiro.
Os blocos marcados “Bash e Fish” são compartilhados; onde a sintaxe difere,
execute somente a opção do seu shell. As definições em `prepared/` são entradas; os planos
congelados e resultados ficam em `runs/`. Leia [DESIGN.md](DESIGN.md) para o protocolo
científico. Este guia não transforma as escolhas provisórias do estudo em parâmetros
validados, nem reproduz os sete trials históricos de PILOT-RERUN.md.

## 1. Ambiente e dados

Bash:

```bash
nix develop -c bash
command -v llmctxbench
llmctxbench --help
command -v gcloud
```

Fish:

```fish
nix develop -c fish
command -v llmctxbench
llmctxbench --help
command -v gcloud
```

Use o ambiente instalado do projeto; o shell Nix fornece Python e PYTHONPATH.
O help deve mostrar `--env-file`. Se não mostrar, o executável instalado não contém
essa mudança: atualize o ambiente antes de continuar. Não use um CLI antigo com
estas instruções. O SDK Gcloud precisa estar instalado e autenticado separadamente.

Pré-requisitos locais:

- Release `datasets/cloud-opsbench/suite-canonical-full-v2` materializada, usada
  tanto por `config/base.json` quanto pelo Dockerfile do servidor.
- Checkout upstream em `/tmp/cloud-opsbench-upstream`, revisão
  `0a9faaa95371e5272c936908010bf257e455d776`, necessário para avaliação determinística.
- Dependências do projeto disponíveis. O servidor canônico não precisa do upstream.

Bash:

```bash
test -f datasets/cloud-opsbench/suite-canonical-full-v2/cloudopsbench.manifest.json
test "$(git -C /tmp/cloud-opsbench-upstream rev-parse HEAD)" = 0a9faaa95371e5272c936908010bf257e455d776
```

Fish:

```fish
test -f datasets/cloud-opsbench/suite-canonical-full-v2/cloudopsbench.manifest.json
test (git -C /tmp/cloud-opsbench-upstream rev-parse HEAD) = 0a9faaa95371e5272c936908010bf257e455d776
```

Se os dados ainda não existem, siga o [runbook da release canônica](../../tools/cloud_opsbench/CANONICAL-V2-RUNBOOK.md)
para construir e verificar a release completa a partir das fontes nativas. Não
substitua a release completa pela piloto: seleção e imagem dependem da completa.
Os scripts de preparação do estudo também dependem do perfil histórico indicado
em [DESIGN.md](DESIGN.md); não é necessário regenerar `prepared/` para usar o pacote.

## 2. Configuração sugerida e segredos

Bash:

```bash
STUDY=experiments/cloud-opsbench-adaptive
ENV_FILE="$STUDY/.env"
cp -n "$STUDY/config/.env.example" "$ENV_FILE"
chmod 600 "$ENV_FILE"
cp -n "$STUDY/config/cloud-run.example.sh" "$STUDY/config/cloud-run.local.sh"
```

Fish:

```fish
set -g STUDY experiments/cloud-opsbench-adaptive
set -g ENV_FILE "$STUDY/.env"
cp -n "$STUDY/config/.env.example" "$ENV_FILE"
chmod 600 "$ENV_FILE"
cp -n "$STUDY/config/cloud-run.example.fish" "$STUDY/config/cloud-run.local.fish"
```

Edite o `.env` e a configuração Gcloud correspondente ao seu shell. `cp -n` preserva cópias locais existentes.

| Arquivo | Responsabilidade |
| --- | --- |
| `config/base.json` | Modelo, limite de saída, ferramentas, dataset, tracing e janela |
| `prepared/definitions/*.json` | Braço/política; herda workload e base |
| `.env` local | Caminho upstream, URL MCP e, opcionalmente, chave local |
| `config/cloud-run.local.sh` ou `.fish` | Projeto, região, serviço, imagem e identidade Gcloud |

`--env-file` deve vir **antes** do subcomando. O ambiente já exportado prevalece
sobre o arquivo; o arquivo não é descoberto automaticamente e seus valores não são
interpolados. Não escreva `$(gcloud ...)` ou `${SERVICE_URL}` no `.env`: seriam texto
literal. Ele é carregado somente dentro do processo `llmctxbench`; não configura
Gcloud, o shell ou scripts Python independentes. Não execute `source .env`.

Para disponibilizar a chave sem colocá-la no histórico:

Bash:

```bash
read -r -s -p 'OpenAI API key: ' OPENAI_API_KEY
printf '\n'
export OPENAI_API_KEY
```

Fish:

```fish
read -s -P 'OpenAI API key: ' OPENAI_API_KEY
and set -gx OPENAI_API_KEY "$OPENAI_API_KEY"
```

O JSON deve conter referências, nunca chaves literais. A implementação atual
preserva referências `api_key` e credenciais MCP no planejamento, mas ainda não
rejeita todos os segredos literais nem garante sanitização em todos os caminhos de
erro/avaliação. Não compartilhe logs brutos sem revisão. Arquivos locais estão
ignorados pelo Git; isso não cifra seu conteúdo. Em CI use injeção de segredos.

## 3. Revisar o experimento e validar offline

Revise `config/base.json`: modelo provisório `gpt-6-luna`, esforço low, saída máxima
4.096, `max_steps=20`, janela 12. Confirme disponibilidade e preços antes de executar;
o nome configurado não garante disponibilidade. Uma mudança exige planos novos e
registro do commit/configuração. Preserve planos antigos.

Bash e Fish:

```sh
python experiments/cloud-opsbench-adaptive/scripts/validate.py
```

O script verifica as 57 definições e cria planos temporários com endpoint/token
fictícios, sem chamadas a LLM ou ao MCP. Não execute esses planos temporários.
Inline e local não precisam de MCP. Os braços que contêm o candidato `provider`
precisam da URL real ao planejar; o token só precisa existir ao executar.

A calibração tem 12 requests por braço. O piloto `mixed-s391` tem 24 por braço,
com static-inline, static-local, static-provider, round-robin, adaptive-tokens e
adaptive-latency. A matriz completa tem 1.332 investigações antes dos retries.
Execute um braço por vez, começando pela calibração. Não corte a sequência adaptativa
com seletores: histórico, ordem e janela são parte do experimento.

Para reproduzir a seleção em um destino novo, mantendo o perfil histórico disponível:

Bash e Fish:

```sh
python experiments/cloud-opsbench-adaptive/scripts/prepare.py --destination /tmp/cloudops-study-reproduction
```

O script recusa sobrescrever destinos. Como os caminhos `extends` variam com o
destino, compare seleção, requests e políticas, não hashes de arquivos com caminhos
diferentes.

## 4. Preparar Gcloud e construir a imagem

As etapas de nuvem geram custos. O servidor é privado por IAM, mas alcançável via
HTTPS pelo provedor. Revise a configuração local antes de carregá-la; `source`
executa código do shell escolhido, por isso este arquivo deve conter apenas configurações confiáveis.

Bash:

```bash
source "$STUDY/config/cloud-run.local.sh"
gcloud auth login
gcloud auth list
gcloud projects describe "$PROJECT_ID"
gcloud run services list --project="$PROJECT_ID" --region="$REGION"
gcloud artifacts repositories list --project="$PROJECT_ID" --location="$REGION"
gcloud meta list-files-for-upload
```

Fish:

```fish
source "$STUDY/config/cloud-run.local.fish"
gcloud auth login
gcloud auth list
gcloud projects describe "$PROJECT_ID"
gcloud run services list --project="$PROJECT_ID" --region="$REGION"
gcloud artifacts repositories list --project="$PROJECT_ID" --location="$REGION"
gcloud meta list-files-for-upload
```

A seleção de upload em `.gcloudignore` inclui o dataset completo e exclui `.env`,
credenciais e resultados. Confira antes de enviar. Habilite as APIs se necessário:

Bash e Fish:

```sh
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com --project="$PROJECT_ID"
```

Crie o repositório apenas se ainda não existir. A identidade do build precisa de
permissão para publicar nele; a identidade do deploy precisa das permissões de
Cloud Run e de uso da conta de serviço de execução. Não conceda Owner como atalho.

Bash e Fish:

```sh
gcloud artifacts repositories create "$REPOSITORY" --repository-format=docker \
  --location="$REGION" --project="$PROJECT_ID"
gcloud builds submit . --project="$PROJECT_ID" --region="$REGION" \
  --config=tools/cloud_opsbench/cloud_run/cloudbuild.yaml \
  --substitutions="_IMAGE=$IMAGE" --timeout=3600s
```

Registre o ID do build. Se falhar, examine `gcloud builds log BUILD_ID` com os mesmos
`--project` e `--region` antes de reenviar os dados. O Dockerfile usa `uv sync --locked`;
falha de lockfile precisa ser resolvida antes do deploy, sem remover `--locked`.

## 5. Subir o MCP privado

Bash:

```bash
gcloud run deploy "$SERVICE" --image="$IMAGE" \
  --project="$PROJECT_ID" --region="$REGION" \
  --no-allow-unauthenticated --ingress=all \
  --cpu=2 --memory=4Gi --concurrency=1 --min=0 --max=1 --timeout=300
gcloud run services add-iam-policy-binding "$SERVICE" \
  --project="$PROJECT_ID" --region="$REGION" \
  --member="$INVOKER_MEMBER" --role=roles/run.invoker
SERVICE_URL=$(gcloud run services describe "$SERVICE" \
  --project="$PROJECT_ID" --region="$REGION" --format='value(status.url)')
export CLOUD_OPSBENCH_MCP_URL="${SERVICE_URL}/incidents/{instance_id}/surfaces/diagnostic/mcp"
```

Fish:

```fish
gcloud run deploy "$SERVICE" --image="$IMAGE" \
  --project="$PROJECT_ID" --region="$REGION" \
  --no-allow-unauthenticated --ingress=all \
  --cpu=2 --memory=4Gi --concurrency=1 --min=0 --max=1 --timeout=300
gcloud run services add-iam-policy-binding "$SERVICE" \
  --project="$PROJECT_ID" --region="$REGION" \
  --member="$INVOKER_MEMBER" --role=roles/run.invoker
set -g SERVICE_URL (gcloud run services describe "$SERVICE" \
  --project="$PROJECT_ID" --region="$REGION" --format='value(status.url)')
set -gx CLOUD_OPSBENCH_MCP_URL "$SERVICE_URL/incidents/{instance_id}/surfaces/diagnostic/mcp"
```

Copie a URL completa **não secreta** para `CLOUD_OPSBENCH_MCP_URL` no `.env` se quiser
reutilizá-la em outra sessão. Preserve literalmente `{instance_id}`. A variável
exportada acima prevalece sobre o `.env`. Use a URL retornada pelo Gcloud, não uma
URL histórica. Não envie chave OpenAI ao container: o MCP serve dados, não chama o LLM.

Registre projeto, região, serviço, URL, build ID, commit, tag/digest e revisão junto
aos resultados, sem tokens:

Bash e Fish:

```sh
gcloud run services describe "$SERVICE" --project="$PROJECT_ID" --region="$REGION" \
  --format='yaml(status.url,status.latestReadyRevisionName,spec.template.spec.containers[0].image)'
gcloud artifacts docker images describe "$IMAGE" --project="$PROJECT_ID" \
  --format='value(image_summary.digest)'
```

Esses limites são parâmetros operacionais do piloto, não capacidade validada nem
limite financeiro. Mínimo zero permite redução automática quando ocioso; não
bloqueia novas chamadas nem equivale a desligar o serviço.

## 6. Autenticar e verificar MCP sem LLM

Para uma conta de usuário autenticada, use o fluxo de desenvolvimento do Cloud Run:

Bash:

```bash
RAW_ID_TOKEN=$(gcloud auth print-identity-token)
```

Fish:

```fish
set -g RAW_ID_TOKEN (gcloud auth print-identity-token)
```

Para uma conta de serviço por impersonação, use em vez disso o comando abaixo.
A identidade operadora precisa de `roles/iam.serviceAccountTokenCreator` na conta;
a conta impersonada deve ser o membro com `roles/run.invoker` no serviço.

Bash:

```bash
RAW_ID_TOKEN=$(gcloud auth print-identity-token \
  --impersonate-service-account="$INVOKER_SERVICE_ACCOUNT" --audiences="$SERVICE_URL")
```

Fish:

```fish
set -g RAW_ID_TOKEN (gcloud auth print-identity-token \
  --impersonate-service-account="$INVOKER_SERVICE_ACCOUNT" --audiences="$SERVICE_URL")
```

Não acrescente `--audiences` indiscriminadamente ao fluxo de conta de usuário.
O audience da conta de serviço é a URL base do serviço, sem a rota do incidente.
Escolha um incidente real da calibração e execute o smoke:

Bash:

```bash
INSTANCE_ID=$(python -c 'import json; print(json.load(open("experiments/cloud-opsbench-adaptive/prepared/selection.json"))["calibration"][0]["instanceId"])')
CLOUD_OPSBENCH_AUTHORIZATION="$RAW_ID_TOKEN" python tools/cloud_opsbench/cloud_run/smoke.py \
  --url "$SERVICE_URL" --instance "$INSTANCE_ID"
export CLOUD_OPSBENCH_AUTHORIZATION="Bearer $RAW_ID_TOKEN"
unset RAW_ID_TOKEN
```

Fish:

```fish
set -g INSTANCE_ID (python -c 'import json; print(json.load(open("experiments/cloud-opsbench-adaptive/prepared/selection.json"))["calibration"][0]["instanceId"])')
env CLOUD_OPSBENCH_AUTHORIZATION="$RAW_ID_TOKEN" python tools/cloud_opsbench/cloud_run/smoke.py \
  --url "$SERVICE_URL" --instance "$INSTANCE_ID"
set -gx CLOUD_OPSBENCH_AUTHORIZATION "Bearer $RAW_ID_TOKEN"
set -e RAW_ID_TOKEN
```

O smoke adiciona `Bearer ` ao token bruto e verifica initialize, catálogo e GetAlerts.
Já `config/base.json` usa `"Authorization": "${CLOUD_OPSBENCH_AUTHORIZATION}"`:
**o ambiente do experimento adaptativo deve conter o header completo**. Não copie
sem adaptação a convenção de token bruto de outros pilotos. O prefixo deve aparecer
uma única vez. HTTP 401/403 exige revisar identidade, token e IAM; não torne o serviço
público para contornar o erro.

Renove o token antes de cada execução e repita a atribuição do header completo.
Tokens expiram e não são renovados automaticamente no processo. Para trabalhos
longos, defina workloads menores antes de planejar; não fragmente ou edite um plano
adaptativo congelado. Uma interrupção deve ser registrada e analisada antes da retomada.

## 7. Plan → execute → eval → export → metrics

Escolha um braço e um diretório novo. Exemplo de calibração inline:

Bash:

```bash
DEFINITION="$STUDY/prepared/definitions/calibration--static-inline.json"
RUN_DIR="$STUDY/runs/calibration--static-inline-$(date -u +%Y%m%dT%H%M%SZ)"
llmctxbench --env-file "$ENV_FILE" plan "$DEFINITION" --output "$RUN_DIR"
llmctxbench status "$RUN_DIR"
```

Fish:

```fish
set -g DEFINITION "$STUDY/prepared/definitions/calibration--static-inline.json"
set -g RUN_DIR "$STUDY/runs/calibration--static-inline-"(date -u +%Y%m%dT%H%M%SZ)
llmctxbench --env-file "$ENV_FILE" plan "$DEFINITION" --output "$RUN_DIR"
llmctxbench status "$RUN_DIR"
```

Inspecione `adaptive-plan.json` e `resolved.json`: modelo, candidatos, sequência,
limites, política e endpoint. Planejamento não chama o provedor. Após revisar custo,
execute; este comando faz chamadas pagas:

Bash e Fish:

```sh
llmctxbench --env-file "$ENV_FILE" execute "$RUN_DIR/adaptive-plan.json"
llmctxbench status "$RUN_DIR"
llmctxbench --env-file "$ENV_FILE" eval "$RUN_DIR/responses.jsonl"
llmctxbench export "$RUN_DIR/evals.jsonl" --to csv --output "$RUN_DIR/results.csv"
llmctxbench metrics "$RUN_DIR"
```

Neste pacote a avaliação Cloud-OpsBench é determinística, com upstream, sem juízes
LLM configurados. Definições com juízes pagos mudam esse custo. Export e metrics
leem artefatos locais. Preserve o diretório inteiro, inclusive manifest, plano,
resolved, respostas, avaliações, traces e `metrics/`. Não atribua zero a avaliações
indisponíveis ou ignoradas após falha de execução.

Repita manualmente com `calibration--static-local.json` e
`calibration--static-provider.json`, usando novos diretórios. Para o primeiro piloto,
troque a definição por `mixed-s391--adaptive-tokens.json` (ou outro dos seis braços).
Use a mesma revisão MCP e parâmetros operacionais entre braços comparáveis. Não
execute braços simultaneamente para comparar latência sem protocolo específico.
Registre aquecimento/cold start, interrupções e renovação de credenciais.

Para retomar, consulte `status` e repita `execute` com o mesmo plano. Não use
`--force` ou `--retry-uncertain` automaticamente: podem repetir chamadas cobradas.
Se o código mudou e o fingerprint divergiu, crie um novo plano; não edite o antigo.
Para refazer apenas análise, repita export/metrics; `metrics --force` substitui
métricas existentes, sem repetir as chamadas do experimento.

Antes de avançar da calibração ao piloto, inspecione consumo, falhas, overflow,
latência, cache, ferramentas e parsing. JRA baixo não é falha estrutural; erros de
autenticação, schema ou implantação exigem diagnóstico. Não remova overflow do
denominador. Estimativas de custo devem incluir retries e infraestrutura e não
representam teto de cobrança.

A matriz com rising/recovery e seeds 392/393 é posterior à revisão do primeiro
piloto. A existência dos arquivos não implica executar a matriz inteira.
[DESIGN.md](DESIGN.md) define comparações entre braços e métricas adicionais de
prazo/orçamento; este pacote não implementa novo agregador nem valida paridade das
métricas oficiais de trajetória.

## 8. Logs e descida

Bash:

```bash
gcloud logging read \
  "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"$SERVICE\" AND resource.labels.location=\"$REGION\"" \
  --project="$PROJECT_ID" --freshness=1h --limit=100
unset CLOUD_OPSBENCH_AUTHORIZATION OPENAI_API_KEY
```

Fish:

```fish
gcloud logging read \
  "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"$SERVICE\" AND resource.labels.location=\"$REGION\"" \
  --project="$PROJECT_ID" --freshness=1h --limit=100
set -e CLOUD_OPSBENCH_AUTHORIZATION
set -e OPENAI_API_KEY
```

Não grave o ambiente completo em logs. Encerrar o terminal não remove Cloud Run.
Para encerrar o endpoint, confirme que o serviço pertence exclusivamente ao estudo
antes de aceitar a confirmação interativa:

Bash e Fish:

```sh
gcloud run services delete "$SERVICE" --project="$PROJECT_ID" --region="$REGION"
```

Para subir novamente, repita deploy/IAM, consulte novamente a URL, gere token e
execute o smoke. Se a URL mudou, gere planos novos. Para liberar também a imagem:

Bash e Fish:

```sh
gcloud artifacts docker images delete "$IMAGE" --project="$PROJECT_ID" --delete-tags
```

Confirme que nenhuma outra tag ou implantação compartilha o digest antes de apagar.
Somente se o repositório for exclusivo e não contiver imagens necessárias:

Bash e Fish:

```sh
gcloud artifacts repositories delete "$REPOSITORY" --location="$REGION" --project="$PROJECT_ID"
```

Builds em andamento, objetos de staging, imagens e logs têm ciclo de vida separado.
Confira builds pendentes e retenção; apagar o serviço não apaga esses recursos.
Preserve dataset/resultados e não exclua projeto, buckets ou identidades compartilhadas.

## Referências e escopo da validação

Comandos conferidos contra o código local e documentação Gcloud em 2026-12-16:
[autenticação de desenvolvimento](https://docs.cloud.google.com/run/docs/authenticating/developers),
[identity tokens](https://docs.cloud.google.com/sdk/gcloud/reference/auth/print-identity-token),
[deploy](https://docs.cloud.google.com/sdk/gcloud/reference/run/deploy) e
[gerenciamento/remoção](https://docs.cloud.google.com/run/docs/managing/services).
O guia não representa um deploy validado na sua conta. A validação offline não
comprova IAM, disponibilidade de modelo, lock/build remoto ou renovação de tokens.
