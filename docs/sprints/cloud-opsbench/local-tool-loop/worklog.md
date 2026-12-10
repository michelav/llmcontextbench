# Registro

## 2026-12-10 — Separação de escopo

Especificação independente de loop de funções e ferramentas, derivada do documento conjunto.
Implementação e testes pendentes. Nenhum recurso remoto alterado.

## 2026-12-10 — Implementação do loop local de ferramentas

- L1: inspecionados `Engine`, `ClientToolStrategy`, `ModelInput`/`ModelResponse` e os
  adapters OpenAI, Claude e Gemini. O controlador já passava apenas resultados da rodada
  anterior; OpenAI remontava a entrada com prompt + última saída + resultados recentes.
  Claude e Gemini também guardavam somente a última resposta de continuação.
- L2/L3: o teste de três rodadas em `Engine` + runtime falso + SDK OpenAI mockado falhou
  antes da alteração nas três estratégias cobertas (`local_function`, `local_mcp` e
  `remote_mcp` client): a terceira entrada não continha `evidence-A`. Após a alteração,
  o histórico explícito do trial conserva prompt, saídas e resultados em ordem. O estado
  fica no `continuation_state` retornado, sem estado mutável compartilhado no adapter.
- L4/L5: a regressão verifica duas ferramentas na primeira rodada, inclusive resultado
  marcado como erro, uma chamada nova na segunda, IDs/ordem, histórico sem duplicação e
  chamadas de ferramentas exclusivamente para as solicitações atuais. Há ainda regressão
  de retry que confirma payload idêntico após timeout e de adapter compartilhado em trials
  independentes. O fluxo usa três rodadas, respeitando `max_steps`.
- L6: regressões mockadas de terceira rodada reproduziram perda de histórico em Claude e
  Gemini. Corrigidos separadamente: Claude acumula mensagens assistant/user no formato de
  conteúdo Anthropic; Gemini acumula contents no formato do protocolo Gemini, preservando
  os blocos de continuação e IDs que os respectivos SDKs retornam.
- L7: os testes existentes de provider MCP, que verificam uma requisição única e falham
  se `MCPRuntime.from_config` for acionado, e de identidade histórica foram mantidos.
- L8: a mudança expõe evidências de rodadas anteriores nas chamadas seguintes e pode
  alterar tokens/latência. Não há equivalência de custo declarada; respostas/artifacts
  antigos não foram alterados. Resultados novos exigem execução/plano separado, quando
  autorizado. Mocks não demonstram efeito em qualidade ou latência de modelos reais.

Arquivos de implementação/teste: `src/ctxbench/ai/models/openai.py`, `claude.py`,
`gemini.py`, `tests/test_remote_orchestration.py` e `tests/test_ai.py`. Nenhuma chamada a
provider real, instalação, deploy, alteração de lockfile ou execução do outro escopo.

Validação: `PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_ai.py
tests/test_remote_orchestration.py tests/test_runtime.py tests/test_runtime_instance_scope.py`
— 99 passaram. `git diff --check` passou. Nenhum provider real foi executado.

## 2026-12-10 — Probe real derivado do plano inline/client/provider

O exemplo foi útil como fonte do dataset, modelo, superfície e incidente, mas não podia
ser executado diretamente para validar o loop local: seleciona `remote_mcp` client/provider
e usa `example.invalid`. Foi derivada em `/tmp` uma definição isolada com somente o
incidente `4d5cb61e…`, `local_function`, superfície `diagnostic`, um trial, mesmo modelo
`gpt-6-luna` e `max_steps=20`. `plan` gerou exatamente um trial.

A execução foi tentada, mas o SDK recusou a criação do cliente porque `OPENAI_API_KEY` não
está configurada. Evidência no response do trial temporário: status `error`, uma tentativa
falha, zero chamadas de modelo e zero chamadas de ferramenta; portanto nenhuma requisição
real foi enviada, nenhum custo foi incorrido e a hipótese sobre modelos reais permanece
sem validação. A estimativa nominal com o preço consultado para GPT-6 Luna é de até
US$ 0,041 em saída se as 20 rodadas usarem 4.096 tokens cada, mais entrada cumulativa,
retries e variações de uso não limitados pelo plano.

Resultado posterior do mesmo plano temporário, executado pelo usuário após disponibilizar
credenciais: o trial terminou `success`, sem retries de provider, com cinco rodadas de
modelo e oito chamadas locais a ferramentas. Os tokens reportados por resposta foram
3.435, 3.481, 4.008, 5.013 e 7.047 de entrada; os prefixos em cache cresceram de 0 para
3.432, 3.478, 4.005 e 5.010 tokens. Essa progressão é evidência compatível com histórico
acumulado em chamadas subsequentes e a execução chegou a uma resposta final sem repetir
ferramentas anteriores. A avaliação determinística do único incidente foi CA=1.0, FA=1.0
e JRA=1.0 (derivados; juiz LLM não usado). O trace registra respostas/resultados, mas não
o payload integral de entrada por requisição; assim, confirma o funcionamento operacional
do loop e corrobora a retenção, porém não permite auditoria literal do conteúdo histórico
recebido em cada rodada. É evidência de um incidente/modelo, não uma conclusão geral sobre
qualidade ou latência.
