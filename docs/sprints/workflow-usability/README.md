# Simplificação do fluxo de experimentos

Status: sprint futura, proposta em 2026-12-11. Não iniciada.

## Objetivo

Reduzir a configuração manual para benchmark e adaptativo sem esconder escolhas
científicas ou alterar runtime, políticas e artefatos canônicos. Cloud-OpsBench é
o caso inicial; mudanças da CLI devem funcionar também para outros datasets.

## Primeira entrega

1. Consolidar exemplos mínimos usando o `extends` existente, separando base comum
   e diferenças entre benchmark/adaptativo. Usar o gerador determinístico existente
   quando suas capacidades forem suficientes, preservando requests expandidos no plano.
2. Propor configuração local explicitamente selecionada para caminhos e endpoints
   não secretos. Definir precedência, resolução de caminhos e registro da configuração
   efetiva antes da implementação. Modelo, população, seed, budgets e política ficam
   na definição experimental. Credenciais permanecem externas e redigidas.
3. Permitir planejamento sem valores de credenciais MCP. Validar referências no plan
   e exigir valores apenas na fase que precisa deles. Consolidar diagnóstico de
   dependências por fase; conectividade opcional, sem chamadas a modelos.
4. Aceitar diretório de execução consistentemente em execute/eval/export/metrics,
   preservando entradas explícitas por arquivo e recusando diretórios ambíguos.
5. Atualizar o caminho operacional recomendado: o ambiente Nix já define PYTHONPATH;
   ferramentas canônicas dispensam upstream, mas o scorer oficial ainda o exige.

## Etapas posteriores

- Gerador `init` de definições comuns, versionadas e editáveis; sem novo interpretador.
- Orquestração opcional das fases existentes, preservando retomada e distinção entre
  avaliação determinística e paga. Não implementar antes de simplificar a configuração.

## Invariantes e aceite

- Preservar schemas, IDs, prompts, budgets, workloads e semântica request-blind.
- Não filtrar overflow previsto, substituir modelos ou introduzir retries silenciosos.
- Congelar configuração efetiva sem gravar segredos; não alterar planos existentes.
- Testar herança e caminhos; planejamento sem credenciais; erro prévio ao provider
  quando faltam credenciais; redação; equivalência arquivo/diretório e ambiguidade.
- Regressões focadas benchmark/adaptativo e datasets existentes, usando mocks.
- Documentar migração opcional e manter definições e caminhos explícitos compatíveis.

## Pontos de implementação

`src/ctxbench/cli.py`, `commands/`, `core/definitions.py`, `util/env.py`,
`adaptive/definition.py`, `workload/builder.py`, exemplos Cloud-OpsBench e guias.
Preferir reutilizar as camadas existentes; não criar novos registries ou alterar
o framework apenas para acomodar configuração específica do dataset.

Esta sprint não bloqueia o planejamento do estudo adaptativo com a ferramenta atual.
