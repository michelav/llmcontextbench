# Investigação e correção do histórico no loop de funções e ferramentas

Status: especificação independente para implementação. Data: 2026-12-10.
Leia AGENTS.md e docs/development/spec-workflow.md. Esta especificação substitui a
fatia S1 da especificação conjunta cloud-run-loop-hardening.

## Objetivo

Reproduzir offline a possível perda de histórico no loop controlado pelo benchmark,
corrigir a causa demonstrada e verificar que as evidências obtidas nas primeiras
rodadas continuam disponíveis ao modelo nas rodadas posteriores. Não assumir que
a repetição de ferramentas, isoladamente, comprove o defeito.

## Escopo

Estratégias local_function, local_mcp e remote_mcp com mcpOrchestration=client.
A execução das ferramentas é controlada pelo cliente nesses três caminhos; o MCP
remoto continua usando seu transporte próprio. Inline e remote_mcp/provider são
regressões obrigatórias, mas não devem mudar de comportamento.

Começar pelo adaptador OpenAI, onde a inspeção identificou recomposição com apenas a
última rodada. Inspecionar também Claude e Gemini: reproduzir com mocks antes de
alterá-los. Se apresentarem o mesmo defeito, corrigi-los em subfatias separadas,
preservando os respectivos formatos, IDs e assinaturas de continuação. Não presumir
que os protocolos sejam intercambiáveis nem implementar uma nova abstração genérica.

## Evidências e hipóteses

Piloto somente para leitura:
`outputs/cloud-opsbench/inline-client-provider-pilot/cloud-run-plan/`.
Nos dois trials remote-client sem resposta, max_steps=20 foi atingido. No incidente
`4d5cb61e…`, GetAlerts e GetResources foram repetidos dez vezes cada, com os mesmos
argumentos. O controlador substitui continuation_state e tool_results a cada rodada;
OpenAIModel._build_input recompõe prompt + última saída + últimos resultados.

O comportamento observado no código deve ser comprovado por teste de terceira rodada.
A contribuição do defeito para qualidade/latência reais continua sendo hipótese até
um novo experimento autorizado. Não executar providers para validar esta correção.

## Invariantes e exclusões

- Preservar IDs, schemas públicos, prompts, modelo, tarefas, incidentes e superfícies.
- Preservar max_steps como número de rodadas, retries, rate limiting e redação.
- Não truncar/resumir histórico, aumentar max_steps ou bloquear chamadas repetidas
  como substituto de correção. Repetições solicitadas pelo modelo continuam permitidas.
- Não reexecutar ferramentas antigas só porque suas chamadas estão no histórico.
- Sem implantação, alteração de MCP server, investigação do 424 ou telemetria nova.
- Sem corrigir o relatório de métricas nesta entrega; a subcontagem de tokens dos
  trials falhos em metrics/comparison.py permanece pendência separada.
- Não instalar dependências, mudar lockfiles ou refatorar áreas não necessárias.
- Preservar o working tree existente, que contém mudanças anteriores não commitadas.

## Contrato de continuação OpenAI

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

## Tarefas e critérios de aceite

- [x] L1. Inspecionar Engine, ClientToolStrategy, ModelInput/ModelResponse e os três
  adaptadores; documentar estado enviado/retornado e a hipótese verificável.
- [x] L2. Criar teste que falha no código atual: A solicita ferramentas, B solicita outra,
  C precisa da evidência de A. Percorrer runtime/Engine normal até o método SDK mockado.
  Na terceira requisição exigir prompt, saída A, resultados A, saída B, resultados B,
  na ordem correta e exatamente uma vez. Um teste de duas rodadas não cobre o defeito.
- [x] L3. Corrigir OpenAI com histórico explícito e estado por execução. Mostrar que o
  teste falhava antes e passa depois, sem chamadas reais.
- [x] L4. Cobrir duas ferramentas na mesma rodada, resultado de ferramenta com erro,
  reasoning/phase quando aplicáveis, retry sem duplicação e execuções independentes.
- [x] L5. Parametrizar o fluxo por local_function, local_mcp e remote-client; mocks
  devem verificar que apenas chamadas novas são executadas e o limite é respeitado.
- [x] L6. Criar regressões de três rodadas para Claude/Gemini com mocks de seus SDKs.
  Se o defeito for demonstrado, corrigir cada adapter em subfatia isolada; caso
  contrário, registrar evidência de que o contrato já preserva a conversa.
- [x] L7. Manter inline e provider: este último deve falhar no teste se a fábrica MCP
  local for acionada. Preservar os testes existentes de identidade histórica.
- [x] L8. Documentar comportamento, compatibilidade e resultado dos testes.

Dado um trial com duas rodadas de ferramentas, quando ocorrer a terceira requisição,
a evidência da primeira rodada ainda estará presente. Dado um retry ou outro trial,
quando o payload for montado, não haverá duplicação ou vazamento de histórico.

## Arquivos prováveis

`src/ctxbench/ai/models/openai.py`, `claude.py`, `gemini.py`;
`models/base.py` e `strategies/client_tools.py` somente se necessário;
`tests/test_ai.py`, `tests/test_remote_orchestration.py` e testes de runtime.
Sem registrar estado mutável no adapter compartilhado.

## Validação e compatibilidade

```sh
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_ai.py tests/test_remote_orchestration.py tests/test_runtime.py tests/test_runtime_instance_scope.py
git diff --check
```

A correção muda o contexto disponível e pode aumentar tokens. Não sobrescrever nem
retomar o piloto antigo misturando implementações: executar uma definição/plano novo
somente quando autorizado. Artefatos anteriores continuam legíveis e não são migrados.
Preservar tokens reportados; não inventar equivalência de custo entre o antes/depois.

Entregar arquivos alterados, teste vermelho/verde, regressões, adaptadores efetivamente
corrigidos e limitações. Não declarar solução da repetição em modelos reais com base
apenas em mocks. Atualizar worklog por subfatia; não fazer commit de alterações alheias.

## Referências

- https://developers.openai.com/api/docs/guides/conversation-state
- https://developers.openai.com/api/docs/guides/migrate-to-responses

Consultadas em 2026-12-10. Para outros providers, verificar contratos locais/SDK e
fontes oficiais antes de alterar a serialização; preservar assinaturas necessárias.
