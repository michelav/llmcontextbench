> Documento histórico substituído pelas especificações independentes
> [loop local](../local-tool-loop/spec.md) e [Cloud Run](../cloud-run-lifecycle/spec.md).
> Não executar o escopo conjunto. A seção de diagnóstico 424 permanece como referência.

# Cloud Run reproduzível, continuação OpenAI e diagnóstico MCP

Status: especificação para implementação; nenhuma implantação ou correção executada nesta etapa.
Data: 2026-12-10. Leia AGENTS.md e docs/development/spec-workflow.md.

## Objetivo e classificação

Automatizar o ciclo de vida do MCP Cloud-OpsBench no Cloud Run, corrigir a perda de
histórico no loop de ferramentas controlado pelo cliente e tornar investigáveis as
falhas de descoberta MCP reportadas pelo provedor. Áreas: ferramentas operacionais,
adaptador de modelo, execução, diagnóstico e documentação. Implementar em fatias
pequenas, sem reescrever a arquitetura ou alterar o desenho experimental.

## Evidências e limites do diagnóstico

Artefatos existentes (somente leitura):
`outputs/cloud-opsbench/inline-client-provider-pilot/cloud-run-plan/`.
Nove trials, seis respostas, duas falhas client por max_steps=20 e uma falha provider.
No incidente `4d5cb61e…`, o cliente repetiu as mesmas duas consultas dez vezes cada.
`ClientToolStrategy` substitui continuation_state e tool_results a cada rodada;
`OpenAIModel._build_input()` recompõe apenas prompt + última saída + últimos resultados.
A implementação perde histórico; sua contribuição causal para a qualidade deve ser
validada em execução futura, não presumida a partir deste piloto.

Falha provider:
- trialId: `5b4692327af4326195bd6a6548f925265792d269eb3a8f8423d3bf27db0fe0e2`;
- incidente: `incident-a57d123821f3b8dcede410e3f4fefd57e4eaad733a9ef9ccb7dc587ccf12225f`;
- 2026-12-10, 19:30:03–19:30:04 UTC (16:30:03–16:30:04 America/Fortaleza);
- OpenAI: `external_connector_error`, `param=tools`, `code=http_error`, HTTP 424,
  erro ao recuperar catálogo `cloud-opsbench`;
- URL base: `https://cloudops-mcp-zprdfxmanq-uc.a.run.app`;
- projeto `llmctxbench`, região `us-central1`, serviço `cloudops-mcp`.

O 424 é observado na interface OpenAI. Não concluir que houve 424 no servidor,
expiração de token, cold start ou problema de IAM sem evidência correlacionada.
Os logs Google ainda não foram fornecidos. Ausência de entrada não prova ausência
absoluta de tráfego: verificar janela, projeto, filtros, exclusões e retenção.

## Invariantes e fora de escopo

- Preservar IDs históricos, artefatos do piloto e leitura/resume antigos. Nunca editar
  respostas, traces ou avaliações históricas para fazer os testes passarem.
- Não mudar prompt, modelo, incidentes, superfícies, max_steps, retries ou scoring.
  max_steps continua contando rodadas cliente; provider não recebe esse limite.
- Não instalar dependências nem alterar lockfiles durante a implementação offline.
- Não executar provedores, deploy, exclusões ou testes remotos sem instrução específica.
- Sem nova telemetria correlacionada tools/list/tools/call no servidor: continua sendo
  a segunda entrega de REMOTE-MCP-ORCHESTRATION.md. Usar os logs existentes.
- Sem retry automático de 424 e sem renovação automática de tokens nesta entrega.
- Sem corrigir agora a subcontagem em metrics/comparison.py: registrar como pendência
  separada (usage vazio nos trials falhos, apesar de metricsSummary ter tokens).
- Não corrigir silenciosamente Claude/Gemini. Inspecionar contratos e preservar
  regressões; a correção desta entrega é OpenAI para loops controlados pelo cliente.
- Não usar aumento de max_steps, bloqueio de chamadas repetidas ou resumo/truncamento
  de histórico como substituto da correção.

## A. Ferramenta operacional Cloud Run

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

## B. Continuação correta do loop cliente OpenAI

Preferir mudança localizada no adaptador OpenAI. O continuation_state deve carregar
histórico serializável acumulado do trial, sem guardar estado mutável no ModelAdapter
(compartilhado entre trials). Reutilizar ModelInput/ModelResponse existentes.

Contrato após duas rodadas de ferramentas:
`prompt, saída1, resultados1, saída2, resultados2` na terceira chamada.
A saída pode conter múltiplos function_call, mensagens e reasoning. Preservar ordem,
call_id, campos de continuação necessários e resultado correspondente exatamente uma
vez; remover apenas campos não aceitos como entrada conforme documentação/SDK.
Nunca misturar saída histórica com ferramentas a executar novamente: só os novos
requested_tool_calls da resposta atual disparam operações.

Estratégia recomendada: adapter devolve estado com o input efetivamente enviado mais
os outputs novos. Na próxima chamada, reutiliza esse estado e acrescenta apenas os
resultados pendentes. A primeira entrada e o formato legado response_output precisam
ter comportamento documentado e coberto. Não usar previous_response_id ou Conversations
API nesta fatia: manter histórico explícito para inspecionar o payload offline.

Requisitos adicionais:
- Não duplicar prompt/instruções nem resultados no histórico; preservar instruções
  sistema/dataset, tarefa, incidente, schemas e parâmetros de geração.
- Não descartar reasoning/phase/identificadores necessários sem teste e justificativa.
- Retry de uma chamada não deve duplicar itens; nenhum estado vaza entre execuções.
- Rate limiting, erros, redação, max_steps e contabilização reportada continuam iguais.
- Abranger local_function, local_mcp e remote_mcp/client via caminho compartilhado.
- Inline e remote_mcp/provider permanecem com sua requisição lógica única; provider
  nunca cria MCPRuntime. Sem mudança de nomes/versões de artefatos públicos.
- A correção altera exposição de contexto e potencialmente tokens/latência. Documentar
  mudança semântica: resultados novos pertencem a execução/plano separado, não a um
  resume misturando implementações no piloto antigo.

## C. Diagnóstico do 424 e guia de logs

Entregar consultas copiáveis no guia e testes do gerador de filtros. Primeira consulta
sem filtro de status ou URL, janela de dois minutos antes/depois, todas as revisões:

```text
resource.type="cloud_run_revision"
resource.labels.project_id="llmctxbench"
resource.labels.service_name="cloudops-mcp"
resource.labels.location="us-central1"
timestamp>="2026-12-10T19:28:00Z"
timestamp<="2026-12-10T19:32:00Z"
```

Comando de leitura para o operador (não executado por esta especificação):

```sh
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="cloudops-mcp" AND resource.labels.location="us-central1" AND timestamp>="2026-12-10T19:28:00Z" AND timestamp<="2026-12-10T19:32:00Z"' \
  --project=llmctxbench --order=asc --limit=500 --format=json > cloudops-window.json
```

Se atingir o limite, dividir a janela/paginar; não tratar export truncado como cobertura
completa. O arquivo pode conter URLs/IPs: fornecer sanitização antes de compartilhar.

Passos de análise:
1. Request logs: `run.googleapis.com/requests`; observar timestamp, httpRequest.status,
   requestMethod, requestUrl, latency, userAgent, trace, revision_name e instanceId
   quando disponíveis. Depois estreitar pela rota do incidente, incluindo redirects.
2. Container logs: stdout/stderr; procurar traceback, erros de inicialização, leitura
   do dataset, protocolo/Host, encerramento de conexão e ferramentas. Não assumir que
   logs comuns identifiquem o método JSON-RPC ou incluam corpo da requisição.
3. System logs: varlog/system; procurar startup, encerramento, falta de memória e
   disponibilidade. Correlacionar por tempo, revisão e instância; trace quando presente.
   Não prometer correlação automática stdout/request sem instrumentação existente.
4. Interpretar 401/403, 404/redirect, 429, 5xx, conexão interrompida e respostas 200
   com falhas de protocolo como hipóteses diferentes. Um status 200 isolado não prova
   que tools/list tenha sido interpretado com sucesso pela OpenAI.
5. Sem registros correspondentes: ampliar janela e verificar projeto/serviço, retenção,
   exclusões e permissões; investigar a camada conector/transporte. Não culpar Cloud Run.
6. Correlacionar com erro, horário e request ID OpenAI se já disponível no trace.
   Não confundir x-cloud-trace-context com request ID OpenAI. Não inventar correlação
   trial→request exata antes da segunda entrega de telemetria.

O relatório deve separar fatos, hipóteses, evidência faltante e próximo teste. Se logs
não estiverem disponíveis, entregar o roteiro e registrar causa indeterminada. Não
é critério de aceite offline descobrir uma causa que depende de logs externos.

## Fatias, tarefas e aceite

### S1 — Regressão e correção do histórico (independente)
- [ ] T1. Reproduzir o defeito com três respostas SDK mockadas: A solicita ferramentas,
  B solicita outra ferramenta e C depende da evidência de A.
- [ ] T2. Testar pelo Engine/runtime normal até mock de responses.create(); no terceiro
  payload exigir todas as saídas e resultados prévios, em ordem, uma única vez.
- [ ] T3. Corrigir estado no adaptador; preservar comportamento do controlador genérico.
- [ ] T4. Cobrir duas ferramentas na mesma rodada, resultado com erro, retry, reasoning,
  duas execuções independentes e max_steps. Usar fixtures, sem SDK remoto.
- [ ] T5. Regressões inline, local_function/local_mcp/remote-client e provider com fábrica
  MCP que falha caso seja acionada. Preservar os testes Claude/Gemini existentes.
Arquivos: ai/models/openai.py; models/base.py e strategies/client_tools.py somente se
necessário; tests/test_ai.py e tests/test_remote_orchestration.py.
Aceite: o teste de terceira rodada falha antes e passa depois; contagens de chamadas
não aumentam por repetição de histórico. Commit sugerido: fix(openai): preserve client tool history.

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

### S4 — Logs e entrega ao operador (depende contrato S3; leitura independente)
- [ ] T13. Implementar geração/export de consultas; guia com a janela histórica acima.
- [ ] T14. Fixtures JSON Google: 403, 503, 200 sem prova de sucesso MCP e janela vazia;
  saída sanitizada sem headers/tokens, sem converter hipótese em diagnóstico.
- [ ] T15. Guia ponta a ponta com local versus Cloud Shell, custos qualitativos, token
  temporário, upload, build, revisão/digest, smoke, configuração dos dois braços,
  novo plano após endpoint real, inspeção e remoção de recursos residuais.
- [ ] T16. Atualizar worklog com arquivos/testes/limitações e fornecer prompt de operação.
Aceite: outro operador consegue localizar os logs sem pesquisar pelo status 424;
limites de correlação e falta de logs históricos permanecem explícitos.
Commit sugerido: docs(cloud-opsbench): diagnose provider MCP connector failures.

## Validação e entrega

Após S1: `PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_ai.py tests/test_remote_orchestration.py tests/test_runtime.py tests/test_runtime_instance_scope.py`.
Após S2–S4: executar arquivo novo de testes do tooling, mais os testes afetados.
Não repetir suites amplas sem motivo. `git diff --check` ao final.
Não criar commits automaticamente sobre o working tree atual: há alterações anteriores
não commitadas. Sugestões de mensagens acima são para commits isolados revisados.

Reportar por fatia: arquivos, comando e resultado dos testes, decisões, pendências e
limitações. Só declarar build/deploy/destruição verificados quando realmente executados
pelo operador; mocks não certificam permissões, cotas, imagem ou conectividade reais.

## Referências técnicas

- https://developers.openai.com/api/docs/guides/conversation-state
- https://developers.openai.com/api/docs/guides/migrate-to-responses
- https://docs.cloud.google.com/run/docs/logging
- https://docs.cloud.google.com/run/docs/troubleshooting/overview

Consultadas em 2026-12-10. Manter campos necessários de histórico; consultar a versão
instalada do SDK antes de assumir serialização. Não é necessário ampliar a arquitetura.
