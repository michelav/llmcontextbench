# Registro

## 2026-12-10 — Especificação e plano por fatias

Criados spec.md e PROMPT.md para os três itens solicitados. Inspecionados os pontos de
continuação OpenAI, contratos Claude/Gemini e workflow de especificações. Consultadas
documentações oficiais de estado de conversação e logs Cloud Run.

Decisões: histórico explícito no adaptador OpenAI; tooling operacional separado;
teardown por ownership; diagnóstico 424 sem pressupor status igual no servidor.
Telemetria correlacionada, métricas e chamadas reais permanecem fora de escopo.

Nenhuma implementação, chamada paga, deploy, exclusão ou acesso a logs Google realizado.
Estado das fatias: S1–S4 pendentes. Tokens indisponíveis.

## 2026-12-10 — Escopo separado

Documento substituído por local-tool-loop e cloud-run-lifecycle a pedido do usuário.
Investigação histórica do 424 permanece referência, fora do aceite das duas entregas.
