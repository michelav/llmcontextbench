# Registro

## 2026-12-10 — Separação de escopo

Especificação independente de ciclo de vida Cloud Run, derivada do documento conjunto.
Nenhum recurso remoto alterado.

## 2026-12-10 — Implementação offline S2/S3/S4

- T6–T7 concluídos: `tools/cloud_opsbench/cloud_run.py` cria archive tar normalizado,
  manifesto schemaVersion=1, Dockerfile e valida adapter. Testes cobrem identidade de
  bytes, dirty state, espaços, `.env`, symlink externo e destino existente.
- T8 concluído: guia descreve preparação local e build remoto; nenhum Docker ou download
  foi executado.
- T9–T10 parcialmente concluídos: CLI inclui plano de deploy com validação de conta,
  projeto e billing, state, inspect, smoke,
  destroy com confirmação e ownership, e consulta de logs. Deploy é uma chamada
  `gcloud run deploy --source`; state registra o serviço, mas não inventaria de forma
  completa os artefatos intermediários do Cloud Build/Artifact Registry. Falhas entre
  ações auxiliares e recuperação automática ainda não têm cobertura integral.
- T11–T12 parcialmente concluídos: 8 testes usam fixtures e mocks para archive, dry-run,
  recurso reutilizado, smoke sem impressão do token, consulta e erro IAM. Ainda faltam
  casos mockados explícitos para 401/403 MCP, deploy parcial/retomada, projeto incorreto,
  inventário completo e idempotência real de recursos ausentes.
- C1–C5 concluídos como documentação/funcionalidade básica: guia host/Cloud Shell,
  riscos/custos, logs explícitos e referência ao roteiro histórico. A consulta real de
  logs usa subprocesso mockável e só roda com `--read`.

Arquivos: `tools/cloud_opsbench/cloud_run.py`, `tools/cloud_opsbench/CLOUD-RUN.md`,
`tests/test_cloud_opsbench_cloud_run.py` e este worklog. O pacote e o state ficam fora
dos artefatos JSONL do benchmark. Nenhuma mudança foi feita em servidor MCP, prompts,
runtime cliente, avaliação ou métricas.

Validação executada: `PYTHONPATH=src .venv/bin/python -m pytest -q
tests/test_cloud_opsbench_cloud_run.py` — 8 passaram; `git diff --check` — passou.
Não foram executados comandos gcloud reais, build, deploy, smoke remoto ou exclusão.
Permissões IAM, quotas, disponibilidade/compatibilidade das imagens, rede, desempenho
e custos permanecem sem validação real. Os nomes de flags do gcloud e o comportamento
de integração da imagem devem ser confirmados pelo operador antes do uso na nuvem.

## 2026-12-10 — Correção após build Cloud Build

O log do build `c514163c-2001-4348-9392-7e4c41536151` mostrou que `uv sync` falhou
porque `pyproject.toml` não estava no container. Causa: `_files()` percorria com
`rglob` mesmo quando recebia um arquivo isolado, omitindo também `uv.lock` e
`README.md` do archive. A função agora inclui diretamente o arquivo e o teste de
package verifica os três arquivos raiz. Validação local: 8 testes passaram e
`git diff --check` passou. Nenhum novo build foi iniciado.

## 2026-12-10 — Substituição por Dockerfile e guia fish

O usuário pediu abandonar o helper e usar uma imagem padrão, configuração
explícita e um procedimento de build/publicação/execução/remoção compatível com
fish. O log Cloud Build confirmou `pyproject.toml` ausente no archive; apesar da
correção local anterior, o fluxo do archive/helper foi descartado a pedido.

- Adicionado `tools/cloud_opsbench/cloud_run/Dockerfile`, com Python 3.12 e uv
  fixados por digest, dependências `uv sync --locked`, release completa e servidor
  em `0.0.0.0:8080`.
- Adicionados `cloudbuild.yaml` e `.gcloudignore` allowlistado para build da imagem
  direto do working tree com código local e release canônica.
- Adicionado `smoke.py` em stdlib: initialize, catálogo e GetAlerts sem LLM; token
  apenas do ambiente e não impresso.
- Reescrito `tools/cloud_opsbench/CLOUD-RUN.md` com variáveis/propriedades,
  comandos fish de build, deploy privado, smoke, logs e remoção; atualizada esta
  especificação para o fluxo escolhido.
- Removidos `tools/cloud_opsbench/cloud_run.py` e o teste dedicado ao helper. O
  pacote antigo e `/tmp/cloudops-mcp-state.json` foram preservados; nenhum build,
  deploy, trial ou exclusão foi executado por esta mudança.

Validação local: `py_compile` do smoke passou, blocos fish do guia passaram em
`fish -n`, configuração YAML do Cloud Build foi analisada e `git diff --check`
passou. Não foram executados testes de provedor, gcloud, build, deploy, smoke
remoto ou exclusão. O gcloud não está instalado neste ambiente, então a seleção
efetiva de arquivos do `.gcloudignore` deve ser confirmada pelo operador com
`gcloud meta list-files-for-upload` antes do envio. O upload ainda contém a
release completa (cerca de 3,6 GiB) e pode demorar; Cloud Build recebe
projeto/lock na raiz diretamente e não retém `source.tar` como camada de imagem.
IAM, APIs, quotas, compatibilidade da imagem, rede, desempenho e custos não foram
validados na nuvem.

## 2026-12-11 — Corrigir startup que sincronizava dependências dev

Os logs da revisão `cloudops-mcp-00001-t95` mostraram que `uv run` tentava
sincronizar novamente o projeto em runtime, incluindo `specify-cli` do grupo dev,
e falhava porque a imagem slim não contém Git. O Dockerfile agora inicia
diretamente `/app/.venv/bin/python`, usando o ambiente produzido por `uv sync`
durante o build e sem resolução/sincronização em runtime. O guia recomenda tag
nova por build. Nenhum build ou deploy foi executado; confirmação remota pendente.

## 2026-12-11 — Guia de workloads e autorização MCP

- Traduzi `tools/cloud_opsbench/CLOUD-RUN.md` para inglês e completei a sequência
  build, deploy, smoke, plan, execute, eval, export, metrics, logs e remoção,
  usando comandos fish.
- Corrigi o cabeçalho Authorization do experimento para incluir `Bearer ` antes
  do ID token bruto. O smoke já acrescenta esse esquema por conta própria; o
  cliente benchmark usa o valor do cabeçalho diretamente.
- Registrei no guia a configuração correta do token e da chave OpenAI, o refresh
  do token e a necessidade de planejar em um diretório novo após alterar a
  definição.

Arquivos: `tools/cloud_opsbench/CLOUD-RUN.md`,
`outputs/cloud-opsbench/inline-client-provider-pilot/experiment-cloud-run.json`
e este worklog. Validação documental: `git diff --check`; nenhum comando gcloud,
build, deploy, trial ou avaliação foi executado nesta alteração.
