# Orquestração de remote_mcp pelo cliente ou pelo provedor

## Objetivo experimental

Comparar duas configurações de `remote_mcp` com o mesmo endpoint HTTPS, release, superfície `diagnostic`, incidentes, modelo e prompt. Em `client`, o LLMCtxBench controla cada rodada. Em `provider`, a OpenAI Responses API descobre e invoca as ferramentas. O benchmark ainda inicia o trial, registra o resultado e mede a duração ponta a ponta. Implementar primeiro a integração OpenAI e, em uma segunda entrega, a telemetria do servidor.

O piloto de referência está em `outputs/cloud-opsbench/canonical-v2-inline-remote-gpt6-luna-pilot-new-prompt/plan/`. Consultar `resolved.json` e campos selecionados de `responses.jsonl`. Um dos trials atingiu o limite de 20 rodadas após 40 chamadas de ferramenta. Usar esse caso para distinguir as unidades dos limites.

## Primeira entrega — execução e observabilidade pelo provedor

1. **Configuração e identidade.** Adicionar `mcpOrchestration` às configurações de provisionamento. Aceitar `client` e `provider` apenas para `remote_mcp`. Omitir o campo em uma configuração remota equivale a `client`. Manter os IDs históricos byte a byte para omissão e `client` explícito. Incluir o discriminador `provider` na geração e reconstrução da identidade canônica, mesmo se o nome da configuração for reutilizado. Propagar o modo efetivo pelo plano resolvido, trial, requisição de runtime, resposta, export e agrupamentos de métricas. Preservar leitura e resume de artefatos anteriores. Verificar os serializadores manuais e o round-trip do fluxo adaptativo.
2. **Runtime e estratégia.** Resolver a URL por incidente, superfície, instruções e credenciais antes de selecionar o controlador. Preservar o loop atual para `client`. Para `provider`, executar uma requisição lógica ao modelo sem criar `MCPRuntime` e sem descoberta ou chamada de ferramentas pelo benchmark. Reutilizar a montagem do prompt para preservar instruções de sistema e dataset, tarefa e incidente. Manter rate limiting, retries, tratamento de falhas e redação de segredos. Recusar explicitamente provedores sem suporte antes de chamar a API.
3. **Adaptador OpenAI.** Acionar o construtor existente `_build_native_mcp_tools()` no payload efetivamente enviado por `generate()` a `responses.create()` quando o modo for `provider`. Enviar `type: "mcp"`, URL resolvida, label e configurações aplicáveis. Em `client` continuar enviando `type: "function"`. Conciliar `allowed_operations` da superfície com `allowed_tools` e eventuais restrições adicionais. Distinguir ausência de restrição de uma lista vazia. Se uma restrição não puder ser representada, falhar explicitamente. Usar `require_approval: "never"` no piloto e rejeitar opções que exijam um fluxo de aprovação ainda não implementado.
4. **Orçamento.** Registrar no plano a política efetiva por braço. `max_steps` conta rodadas do cliente. No modo nativo, explicitar o limite realmente aplicado pelo provedor ou sua ausência. Uma opção compartilhada no plano não deve dar a entender que o mesmo limite de rodadas foi imposto aos dois braços.
5. **Trace e métricas.** Reutilizar `trace.nativeMcp` para os eventos reportados pela OpenAI, incluindo chamadas, descoberta e erros disponíveis. Preservar uso de tokens reportado e resposta final. Distinguir falha de ferramenta recuperada pelo modelo de falha do trial. Contar chamadas a partir dos eventos observáveis, com proveniência derivada. Representar como indisponíveis rodadas internas, tempos por ferramenta e contagens que a cobertura não permita determinar. Revisar os zeros iniciais do coletor e sua propagação até o export. No modo nativo, a duração da requisição ao provedor inclui as interações MCP. Evitar dupla contagem. Usar o campo explícito de orquestração ao agrupar os braços, pois `native_mcp_observable` também pode ser verdadeiro em trials controlados pelo cliente.
6. **Exemplo e documentação.** Derivar uma definição de `tools/cloud_opsbench/examples/canonical-v2-inline-remote-gpt6-luna-pilot.json`. Definir `remote-client` e `remote-provider`, selecionando ambos para o mesmo modelo. Compartilhar as condições descritas no objetivo. Documentar ativação, compatibilidade, unidades das métricas, limites e como validar offline.

### Entradas no código

| Área | Arquivos iniciais relativos à raiz |
|---|---|
| Configuração, serialização e identidade | `src/ctxbench/core/provisioning.py`, `src/ctxbench/benchmark/models.py`, `src/ctxbench/benchmark/runspec_generator.py`, `src/ctxbench/util/artifacts.py` |
| Propagação ao runtime | `src/ctxbench/benchmark/runtime_adapter.py`, `src/ctxbench/adaptive/definition.py`, `src/ctxbench/adaptive/runtime_adapter.py`, `src/ctxbench/runtime/runtime.py` |
| Seleção e payload real | `src/ctxbench/ai/engine.py`, `src/ctxbench/ai/strategies/client_tools.py`, `src/ctxbench/ai/models/openai.py` |
| Observabilidade e export | `src/ctxbench/ai/trace.py`, `src/ctxbench/benchmark/runtime_adapter.py`, `src/ctxbench/metrics/trial_rows.py`, `src/ctxbench/phases/export.py` |

### Aceite offline da primeira entrega

- Gerar um plano com os dois braços e verificar a distinção até o export. Testar um ID histórico conhecido e a mudança isolada de controlador com o mesmo `configurationId`.
- Exercitar o caminho normal de execução do trial com mock de `responses.create()`. No modo nativo, verificar URL por incidente, catálogo permitido, prompt, tipo MCP e resposta final. Fazer o teste falhar se a fábrica de cliente MCP local for acionada. Um teste apenas do construtor de payload não cobre a integração.
- No modo cliente, verificar declarações de função, execução de ferramenta e continuação com o resultado. Rodar regressões de `local_function`.
- Cobrir descoberta com erro, erro recuperável de ferramenta, uso parcial, ausência de telemetria, lista de operações vazia, provedor incompatível e redação de credenciais. Verificar que uma métrica indisponível chega assim ao resultado e ao export.
- Usar fixtures, mocks e `llmctxbench plan`. Seguir o AGENTS.md. O aceite offline independe de deploy, chaves e chamadas pagas.

## Segunda entrega — telemetria correlacionada do servidor

O serviço em `src/ctxbench/adapters/cloud_opsbench/mcp_server.py` já fornece Streamable HTTP e seleciona incidente e superfície pela rota. Instrumentar `tools/list` e `tools/call` nos handlers existentes. Enviar um identificador opaco por tentativa em um cabeçalho nos dois modos. Registrar uma linha JSON por operação com identificador da tentativa, incidente, superfície, operação MCP, ferramenta quando aplicável, duração medida, status e tamanho do resultado em bytes. Excluir credenciais dos logs.

Associar os eventos posteriormente ao trial e à tentativa e disponibilizá-los para análise via `serverMcp`, preservando a resposta original. Validar a correlação com duas tentativas concorrentes no mesmo incidente. Documentar a distinção entre duração medida no servidor e duração ponta a ponta medida no benchmark.

## Uso da primeira entrega

O exemplo `tools/cloud_opsbench/examples/canonical-v2-remote-orchestration-pilot.json`
seleciona `remote-client` e `remote-provider` para o mesmo modelo, incidentes e superfície.
O endpoint `https://example.invalid` é deliberadamente não operacional: substitua-o pelo
mesmo endpoint/release nos dois braços antes de qualquer execução real. Nenhum deploy
ou chamada paga faz parte da validação offline.

`mcpOrchestration` pertence à configuração. Omissão em `remote_mcp` resolve para
`client`; outros tipos de estratégia não aceitam esse seletor. A identidade canônica
continua na versão 2: somente `provider` acrescenta um discriminador. IDs históricos
não são reescritos. Artefatos novos acrescentam o campo aos trials, respostas e metadados;
a leitura de artefatos anteriores assume `client` para `remote_mcp`. Os JSONL continuam
canônicos; CSV e tabelas de métricas são derivados e ganham a dimensão de orquestração.

O plano resolvido registra `orchestrationBudgets`: `max_steps` limita rodadas do cliente,
não chamadas de ferramentas (20 rodadas podem conter 40 chamadas). No braço provider
não se aplica esse limite; não configuramos um limite nativo de chamadas. O limite de
saída do modelo continua aplicável. Apenas OpenAI é suportada nesta entrega, sempre
com `require_approval: "never"`. As listas de operações e ferramentas permitidas são
intersectadas; uma lista vazia permanece vazia.

`trace.nativeMcp` preserva chamadas e descoberta reportadas. Erros de ferramentas não
transformam automaticamente uma resposta final recuperada em falha do trial. A contagem
é derivada dos eventos de chamada observados e não afirma cobertura de tentativas
internas. Sem chamadas observáveis, a contagem é indisponível. Rodadas internas e duração
por ferramenta são indisponíveis (`null`, célula vazia no CSV). Tokens mantêm a
completude reportada. A duração da chamada OpenAI inclui MCP; não se soma uma duração
MCP estimada. A telemetria correlacionada do servidor permanece na segunda entrega.

Validação offline do código local (sem instalar dependências):

```sh
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_remote_orchestration.py tests/test_ai.py tests/test_provisioning_configurations.py tests/test_runtime.py tests/test_runtime_instance_scope.py tests/test_adaptive_contracts.py tests/test_metrics.py
```

O teste principal usa os comandos de plano, execução e export com fixtures locais e
mock de `responses.create()`, e falha se `MCPRuntime.from_config()` for acionado no braço
provider. Também verifica resume, URL por incidente, prompt, catálogo, tokens parciais,
erros recuperáveis, ausência de telemetria e valores indisponíveis até o CSV. O teste dos
dois braços verifica funções, execução e continuação no cliente. Testes adicionais
cobrem identidade canônica histórica, round-trip adaptativo, restrições vazias,
provedor incompatível, aprovação e redação de credenciais.
