# Dockerfile e operação manual do MCP no Cloud Run

Status: implementação local; build/deploy reais ficam a cargo do operador.
Atualizado em 2026-12-10 após abandonar o helper de lifecycle.

## Objetivo

Fornecer um Dockerfile padrão para o servidor MCP Cloud-OpsBench e um procedimento
fish para configurar propriedades, construir/publicar a imagem, implantar, testar
sem LLM, consultar logs e remover somente os recursos dedicados à execução.

## Escopo e invariantes

- Reusar `src/ctxbench/adapters/cloud_opsbench/mcp_server.py`, `uv.lock` e a
  release completa `datasets/cloud-opsbench/suite-canonical-full-v2`.
- Não alterar protocolo, dataset, IDs, superfícies, prompts, runtime cliente,
  semântica de experimentos, avaliação, métricas ou formatos canônicos. A definição
  de workload Cloud Run deve fornecer o cabeçalho HTTP `Authorization: Bearer`
  usando placeholder de token, sem gravar credenciais.
- Não executar modelos, trials, build, deploy ou exclusões durante a implementação.
- Usar Dockerfile e Cloud Build declarativos; comandos explícitos do operador
  controlam Artifact Registry, Cloud Run e remoção.
- Manter Cloud Run privado por IAM, com endpoint HTTPS externo. Não publicar
  serviço anonimamente para contornar autenticação.
- Fixar imagens Python/uv por digest, registrar CPU/memória/concorrência/escala/
  timeout como hipóteses operacionais, não medidas.
- Incluir a release completa no contexto. Excluir `.git`, segredos, caches,
  outputs e outros datasets com allowlist de upload.
- Escrever comandos e exemplos para fish, sem sintaxe bash de export, `$()` ou
  heredoc.
- Registrar recursos/imagens dedicados para remoção. Preservar projeto, APIs,
  buckets/repos compartilhados, logs sob retenção, datasets e resultados.

## Arquivos

- `tools/cloud_opsbench/cloud_run/Dockerfile`: Python 3.12, uv, dependências
  `--locked`, código, release, porta 8080 e comando do servidor.
- `tools/cloud_opsbench/cloud_run/cloudbuild.yaml`: build e push da imagem
  etiquetada para Artifact Registry.
- `.gcloudignore`: allowlist de build context e exclusão de segredos/caches.
- `tools/cloud_opsbench/cloud_run/smoke.py`: smoke MCP sem LLM; credencial lida
  de `CLOUD_OPSBENCH_AUTHORIZATION`, nunca impressa ou persistida.
- `tools/cloud_opsbench/CLOUD-RUN.md`: propriedades e processo completo em fish.
- `docs/sprints/cloud-opsbench/cloud-run-lifecycle/worklog.md`: histórico,
  validações e limitações.

O helper anterior `tools/cloud_opsbench/cloud_run.py` e seus testes foram
abandonados. Arquivos temporários e outputs de deployments anteriores não são
removidos automaticamente.

## Propriedades operacionais padrão

Projeto, região, repositório de imagem, serviço e tag são escolhidos pelo operador.
Configuração Cloud Run do piloto: 2 CPU, 4 GiB, concurrency 1, min 0, max 1,
timeout 300 s, ingresso `all`, autenticação IAM obrigatória. Identidade runtime
padrão sem papéis adicionais para dataset local.

## Validação

Verificar que o Dockerfile copia `pyproject.toml`, `uv.lock`, `src` e a release
completa e executa `uv sync --locked --no-dev --no-editable`; o smoke deve cobrir
initialize, tools/list e GetAlerts sem provedor. Build/deploy/permissões/quota,
rede, desempenho e custos não são validados por testes locais.
