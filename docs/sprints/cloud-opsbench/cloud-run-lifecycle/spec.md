# Instalação e remoção reproduzíveis do MCP no Cloud Run

Status: especificação independente para implementação. Data: 2026-12-10.
Leia AGENTS.md e docs/development/spec-workflow.md. Substitui as fatias operacionais
S2/S3 da especificação conjunta cloud-run-loop-hardening. Não depende da correção do loop.

## Objetivo e escopo

Fornecer script e guia que conduzam empacotamento, implantação privada, inspeção,
verificação MCP e remoção segura de recursos Cloud Run. O operador executa comandos
Google; a implementação deve ser validada offline com mocks.

Contexto existente: projeto llmctxbench, região us-central1, serviço cloudops-mcp,
URL https://cloudops-mcp-zprdfxmanq-uc.a.run.app. Esses valores são exemplos, não defaults
que autorizem modificar/remover o serviço existente. Release canônica completa:
`datasets/cloud-opsbench/suite-canonical-full-v2` (aproximadamente 3,6 GB).
O servidor existente é stateless e suporta Streamable HTTP.

## Invariantes e exclusões

- Reutilizar mcp_server.py e uv.lock; sem mudança de protocolo, conteúdo do dataset,
  IDs, superfície diagnostic, prompts, runtime cliente, avaliação ou métricas.
- Sem chamadas a modelos ou execução automática de experimentos.
- Sem deploy/exclusão real pelo implementador, instalação de dependências ou alteração
  de lockfiles. O usuário operará a infraestrutura com comandos documentados.
- Não criar nova telemetria no servidor, renovação de tokens ou retry de HTTP 424.
- Diagnóstico histórico do 424 fica fora do aceite: entregar apenas acesso básico a
  logs e um link para o roteiro anterior. Não exigir descobrir sua causa para concluir.
- Não assumir ownership do serviço/repositório/bucket já existentes.

## Contrato operacional

Criar uma entrada Python, sugerida `tools/cloud_opsbench/cloud_run.py`, com argparse
(stdlib), e guia `tools/cloud_opsbench/CLOUD-RUN.md`. Reutilizar mcp_server.py, uv.lock
 e a release canônica. Não criar nova CLI pública llmctxbench nem infraestrutura genérica.

Contrato mínimo dos subcomandos:
- `package --dataset-root PATH --output DIR`: operação local; produz contexto de build,
  Dockerfile, archive e manifesto de hashes. Destino novo; sem sobrescrita silenciosa.
- `deploy --package DIR --project ID --region REGION --service NAME --state PATH`:
  sem `--apply`, mostra ações e custos qualitativos; com `--apply`, invoca gcloud por
  argumentos separados, nunca shell=True. Pré-valida ferramentas, conta, projeto,
  billing e recursos. Não faz login interativo nem concede papéis amplos automaticamente.
- `inspect --state PATH`: somente leitura; mostra URL, revisão, digest e recursos.
- `smoke --state PATH --instance ID`: initialize, tools/list e GetAlerts; acesso remoto
  explícito, sem modelo, token obtido em memória ou variável documentada.
- `logs --state PATH --since ISO --until ISO`: por padrão imprime consultas; uma opção
  explícita de leitura consulta gcloud. Aceita projeto/região/serviço sem state para
  investigar o serviço já existente. Nunca exige token OpenAI.
- `destroy --state PATH`: plano de remoção por padrão; `--apply` executa apenas o
  inventário revisado e com destino confirmado por flags de projeto/serviço. Recursos
  preexistentes permanecem protegidos. Repetir a operação deve ser seguro.

Empacotamento:
1. Allowlist de src, pyproject.toml, uv.lock, README e release completa selecionada.
   Excluir .env, .git, caches, outputs, credenciais e links que escapem das raízes.
2. Preservar conteúdo e IDs da release, sem recortar os três incidentes silenciosamente.
   Verificar o manifest e a capacidade de inicializar o adapter offline.
3. Suportar código local não commitado: registrar commit, estado dirty e digest dos
   arquivos efetivamente incluídos. Não depender somente do SHA Git.
4. Python 3.12, uv sync --locked --no-dev --no-editable; servidor em 0.0.0.0:8080.
   Imagens base/toolchain por digest configurável e registrado; não depender de latest.
   Não inventar digests: permitir fornecimento pelo operador e explicar como resolvê-los.
5. Archive reproduzível para entradas idênticas (ordem, timestamps e ownership
   normalizados); operações por streaming, sem carregar 3,6 GB em memória.
6. Manifesto local schemaVersion=1: hashes do archive, código, lockfile, dataset,
   referências das imagens base, comando do servidor e versão do empacotador. Não
   conter segredos. Falha de empacotamento não deve parecer pacote pronto.

Implantação e estado:
- Serviço privado IAM, ingresso HTTPS acessível externamente; nunca tornar público
  para contornar autenticação. Conta runtime sem privilégios adicionais para dataset local.
- Defaults explícitos do piloto: 2 CPU, 4 GiB, concurrency=1, min=0, max=1,
  timeout=300 s. Documentar como hipóteses operacionais, não dimensionamento medido.
- Registrar URL real, revisão e digest da imagem; usar o mesmo serviço nos dois braços.
- State JSON schemaVersion=1 é canônico para operações; registrar cada criação logo
  após sucesso e antes da próxima ação. Não perder inventário em falha parcial.
- Cada recurso: tipo, nome completo, projeto, createdByThisDeployment, estado e vínculo
  com deploymentId. Recursos preexistentes exigem seleção explícita e são marcados
  como reutilizados. Não adotar automaticamente o serviço atual para exclusão.
- Separar package manifest (imutável) de deployment state (mutável); arquivos externos
  aos artifacts do benchmark. Saídas de comandos são derivadas, redigidas.
- Não colocar ID token em argv, arquivos, logs ou state. Documentar credencial
  temporária via CLOUD_OPSBENCH_AUTHORIZATION e sua ausência de renovação automática.
- Guia com dois terminais claramente separados: preparar archive local; upload/build/
  deploy pelo operador no Cloud Shell; voltar ao host do benchmark para planejar.
- Não enviar código pelo git clone como única opção: o piloto usa mudanças não commitadas.

Destruição:
- Plano deve listar serviço, imagens/digests, objetos de staging, conta de serviço e
  bindings criados, indicando o que permanece e por quê. Logs sujeitos à retenção
  não são promessa de remoção; billing residual de imagens/objetos deve ser explicado.
- Nunca excluir projeto, bucket/repositório compartilhado, APIs habilitadas, datasets
  locais ou resultados. Limpar somente objetos/imagens pertencentes ao deployment;
  remover conta/bindings somente quando criados por ele e sem reutilização conhecida.
- Tratar recurso já ausente como sucesso; erro de permissão como falha, não ausência.
- Se state não existe ou não comprova ownership, recusar exclusão automática e imprimir
  instruções de inventário. Suportar plano para serviço legado sem reivindicar ownership.

## Fatias e tarefas

### S2 — Pacote reproduzível local (independente)
- [ ] T6. Implementar package e manifest; templates Dockerfile e allowlist.
- [ ] T7. Testar com dataset mínimo temporário: byte-identidade de dois archives,
  caminhos com espaços, symlink externo recusado, segredo excluído, saída existente,
  lockfile preservado e código dirty registrado.
- [ ] T8. Documentar build remoto; não baixar imagens nem instalar dependências nos testes.
Arquivos: novo cloud_run.py, templates sob tools/cloud_opsbench/cloud_run/, teste dedicado.
Aceite: pacote válido e verificável sem gcloud, rede ou Docker.
Commit sugerido: feat(cloud-opsbench): package reproducible Cloud Run source.

### S3 — Deploy, inspeção, smoke e teardown (depende S2)
- [ ] T9. Planejar/invocar gcloud, persistir estado após cada etapa, distinguir recursos
  criados de reutilizados; extrair URL/revisão/digest de JSON, não de texto localizado.
- [ ] T10. Implementar smoke sem LLM e destroy com plano/--apply/ownership.
- [ ] T11. Fake subprocess e cliente HTTP: falha parcial, retomada, recurso compartilhado,
  projeto errado, token ausente, dry-run sem mutações, 401/403, initialize e catálogo.
- [ ] T12. Testar que destroy não toca projeto, APIs, recursos reutilizados ou artifacts;
  segundo destroy é seguro e erro IAM não é classificado como recurso inexistente.
Aceite: testes validam argumentos exatos e inventário; nenhum comando gcloud real.
Commit sugerido: feat(cloud-opsbench): manage Cloud Run deployment lifecycle.

### S4 — Guia operacional e logs básicos (depende S2/S3)
- [ ] C1. Escrever guia sequencial local/Cloud Shell para package, upload, build,
  deploy, smoke, identificação de revisão/digest, parâmetros de autenticação e teardown.
- [ ] C2. Documentar variáveis temporárias, riscos de expiração, custos qualitativos e
  recursos que continuam cobrando após exclusão do serviço.
- [ ] C3. Implementar geração de consulta por projeto/serviço/região/janela UTC e leitura
  explícita de logs, sem filtrar apenas 424. Testar argumentos com fake subprocess.
- [ ] C4. Vincular o roteiro histórico em ../cloud-run-loop-hardening/spec.md, seção C,
  como referência. A investigação da causa e instrumentação ficam fora desta entrega.
- [ ] C5. Registrar comandos operacionais prontos para o usuário, sem alegar que um
  build/deploy validado apenas por mocks já foi testado na nuvem.

## Aceite observável

1. Dadas as mesmas entradas, package gera archive de hash idêntico e não inclui
   credenciais; links que escapam das raízes e destinos existentes são recusados.
2. Dado deploy sem --apply, nenhuma mutação é executada. Com --apply mockado, estado
   registra cada recurso criado antes de prosseguir e permite inspecionar falha parcial.
3. Dado recurso preexistente, ele é identificado como reutilizado e destroy o preserva.
4. Dado inventário válido, destroy mostra plano; somente aplicação explícita remove
   recursos próprios. Repetição é segura, sem confundir erro IAM com recurso ausente.
5. Dado serviço atual sem state, inspect/logs podem usar seletores explícitos; destroy
   automático é recusado. Não inferir ownership por prefixo de nome.
6. Dado smoke mockado, initialize, tools/list e GetAlerts usam rota do incidente,
   tratamento de erro e credenciais sem impressão/persistência de tokens.
7. Dado operador no Cloud Shell, o guia identifica quais arquivos precisam ser
   transferidos, onde executar cada comando e como recuperar URL/revisão/digest.

## Arquivos, artefatos e validação

Novos: tools/cloud_opsbench/cloud_run.py, templates em tools/cloud_opsbench/cloud_run/,
tools/cloud_opsbench/CLOUD-RUN.md e tests/test_cloud_opsbench_cloud_run.py.
Reutilizar adapters/cloud_opsbench/mcp_server.py sem modificar sua lógica.
Package manifest e deployment state são contratos operacionais novos, schemaVersion=1,
separados dos JSONL canônicos do benchmark. Não migrar artifacts antigos.

```sh
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_cloud_opsbench_cloud_run.py
git diff --check
```

Testes devem usar arquivos mínimos temporários, mock de gcloud/subprocess e HTTP;
não requerer conta Google, rede, Docker ou dataset completo. Verificar nomes com espaços,
falha parcial, dry-run, ownership, sanitização e idempotência. Não instalar dependências.
Atualizar worklog por fatia e reportar o que ficou sem validação real (permissões,
cotas, imagem, rede, desempenho e custo). Preservar alterações anteriores no working tree.

## Referências

- https://docs.cloud.google.com/run/docs/host-mcp-servers
- https://docs.cloud.google.com/run/docs/logging
- https://docs.cloud.google.com/sdk/gcloud/reference/builds/submit
- https://docs.astral.sh/uv/guides/integration/docker/
