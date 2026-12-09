# Piloto de prontidão da canônica v2

Objetivo: verificar geração, acesso às evidências, traces e scoring antes de um
estudo maior. Dois incidentes (menor prompt de cada sistema), três configurações por ferramentas
e um inline Boutique separado, uma repetição: sete trials. A seleção usa apenas tamanho, sistema e ID; não usa
oráculo, categoria nem desempenho anterior. Esta amostra não estima qualidade média.

## Perfil e preparação offline

Na raiz do repositório, use o ambiente declarado no lockfile:

```sh
nix develop
export PYTHONPATH=src
export TIKTOKEN_CACHE_DIR=/tmp/cloudops-tiktoken-cache
python tools/cloud_opsbench/profile_native_prompts.py \
  --dataset-root datasets/cloud-opsbench/suite-canonical-full-v2 \
  --output outputs/cloud-opsbench/canonical-v2-prompts-o200k \
  --encoding o200k_base
python tools/cloud_opsbench/prepare_canonical_v2_pilot.py \
  --dataset-root datasets/cloud-opsbench/suite-canonical-full-v2 \
  --profile outputs/cloud-opsbench/canonical-v2-prompts-o200k \
  --output outputs/cloud-opsbench/canonical-v2-real-pilot
```

Os destinos devem ser novos. Após a preparação, os arquivos existentes podem ser
usados diretamente; não repita os comandos sobre eles. `initial-inputs.jsonl`
contém três registros por incidente: inline/full, funções/diagnostic (10 operações)
e funções/evidence (2 operações). O schema derivado do perfil é versão 2; o runtime,
os datasets e os schemas de trials/responses não foram alterados. Contagens
`o200k_base` são derivadas do conteúdo inicial e schemas genéricos. Framing do
provedor, tokens faturados e custo da investigação inteira não foram medidos.
`familyBytes` mede texto UTF-8 canônico, não tamanho físico do JSON que o contém.

## Resultado do perfil e escolha de escopo

Foram perfilados 754 incidentes, com 2.262 registros. Tokens iniciais de conteúdo:

| Superfície | Mediana | p95 | Máximo |
|---|---:|---:|---:|
| Inline completo | 471.197,5 | 6.303.941 | 12.179.408 |
| Funções diagnostic | 2.049 | 2.054 | 2.059 |
| Funções evidence | 856 | 861 | 866 |

O menor Boutique tem 170.264 tokens; o menor Train-Ticket tem 1.132.338.
Nenhum Train-Ticket cabe inteiro no nano. Portanto `experiment.json` contém seis
trials por ferramentas nos dois sistemas; `experiment-inline.json` contém somente
um trial Boutique. As versões mock têm o mesmo escopo. Não se deve comparar médias
agregadas dessas duas populações como se fossem pareadas. O relatório de seleção
registra a exclusão inline por tamanho; o incidente continua nos testes por ferramentas.

## Modelo e limites

Usamos `gpt-5.4-nano-2026-03-17`, snapshot do nano já usado nos exemplos. Segundo a
[documentação oficial](https://developers.openai.com/api/docs/models/gpt-5.4-nano),
consultada em 2026-12-08, a janela é 400.000 tokens e os preços de referência são
US$ 0,20/1M de entrada e US$ 1,25/1M de saída não cacheada. O modelo está deprecated;
a disponibilidade na conta precisa ser confirmada na execução. Não substitua o
snapshot silenciosamente se houver erro de acesso.

Reserva de saída: 4.096 tokens por chamada, reasoning low; margem assumida de
16.000 tokens para framing; admissão inline até 379.904 tokens de conteúdo.
Essa margem é uma hipótese conservadora, não uso reportado. Não há truncamento.
Cada investigação por ferramentas tem no máximo seis passos; inline faz uma chamada.
São até 37 chamadas de modelo sem retries. O cenário de todas as chamadas usarem
400.000 tokens de entrada e 4.096 de saída custa aproximadamente US$ 3,15;
é uma estimativa conservadora por chamada, não um teto financeiro imposto pelo
runtime. Retries, taxas e variações de preço não estão incluídos. Execute em etapas
e confira o uso antes de continuar. O histórico de ferramentas pode exceder a janela
mesmo quando o prompt inicial cabe.

## Planejar e validar sem provedores

```sh
llmctxbench plan outputs/cloud-opsbench/canonical-v2-real-pilot/experiment.json \
  --output outputs/cloud-opsbench/canonical-v2-real-pilot/real-plan
llmctxbench plan outputs/cloud-opsbench/canonical-v2-real-pilot/experiment-inline.json \
  --output outputs/cloud-opsbench/canonical-v2-real-pilot/real-inline-plan
llmctxbench plan outputs/cloud-opsbench/canonical-v2-real-pilot/experiment-inline-mock.json \
  --output outputs/cloud-opsbench/canonical-v2-real-pilot/mock-inline-plan
llmctxbench plan outputs/cloud-opsbench/canonical-v2-real-pilot/experiment-mock.json \
  --output outputs/cloud-opsbench/canonical-v2-real-pilot/mock-plan
```

Em outro terminal com o mesmo ambiente, mantenha um servidor para a release completa:

```sh
python -m ctxbench.adapters.cloud_opsbench.mcp_server \
  --dataset-root datasets/cloud-opsbench/suite-canonical-full-v2 \
  --host 127.0.0.1 --port 8000
```

Valide o transporte e o runtime com modelo roteirizado, sem provedores:

```sh
python tools/cloud_opsbench/check_canonical_v2_pilot_http.py \
  --pilot outputs/cloud-opsbench/canonical-v2-real-pilot
python tools/cloud_opsbench/check_canonical_v2_pilot_runtime.py \
  --pilot outputs/cloud-opsbench/canonical-v2-real-pilot
export CLOUD_OPSBENCH_UPSTREAM=/tmp/cloud-opsbench-upstream
llmctxbench eval outputs/cloud-opsbench/canonical-v2-real-pilot/scripted-inline-plan/responses.jsonl
llmctxbench eval outputs/cloud-opsbench/canonical-v2-real-pilot/scripted-plan/responses.jsonl
```

O mock padrão do framework não suporta tool calling: as definições mock servem para
planejamento, mas executar suas configurações por ferramentas diretamente na CLI
resulta em `capability_unavailable`. O verificador acima injeta somente no próprio
processo um modelo roteirizado, solicita GetAlerts ou ReadEvidence, verifica a entrega
e a retomada sem duplicação, e retorna uma resposta sintética no formato esperado.
Ele recusa definições de provedores reais e não muda o framework. Saídas em
`scripted-plan` e `scripted-inline-plan`; use destinos novos para repetir a preparação.
A resposta sintética não é uma avaliação da qualidade diagnóstica.

O transporte MCP é HTTP mediado pelo cliente do benchmark; o provedor recebe funções.
Não é MCP hospedado pelo provedor, nem a estratégia `local_mcp` (que continua não
suportada por este dataset). Sucesso offline não valida credenciais, comportamento
do modelo ou contabilização real.

## Execução real, após aprovação de gasto

Configure `OPENAI_API_KEY` pelo mecanismo habitual, sem gravá-la nos arquivos do
experimento. Planejamento não faz chamadas pagas. Os comandos abaixo fazem:

```sh
llmctxbench execute outputs/cloud-opsbench/canonical-v2-real-pilot/real-inline-plan/trials.jsonl --configuration inline
llmctxbench execute outputs/cloud-opsbench/canonical-v2-real-pilot/real-plan/trials.jsonl --configuration local
llmctxbench execute outputs/cloud-opsbench/canonical-v2-real-pilot/real-plan/trials.jsonl --configuration remote
llmctxbench execute outputs/cloud-opsbench/canonical-v2-real-pilot/real-plan/trials.jsonl --configuration local-evidence
```

Pare e investigue erros de autenticação, schema, overflow ou limite de passos antes
de avançar. Reexecutar sem `--force` preserva tentativas já concluídas; tentativas
incertas exigem revisão antes de `--retry-uncertain`. Não descarte falhas do denominador.

Avaliação determinística oficial, sem juiz LLM:

```sh
export CLOUD_OPSBENCH_UPSTREAM=/tmp/cloud-opsbench-upstream
llmctxbench eval outputs/cloud-opsbench/canonical-v2-real-pilot/real-inline-plan/responses.jsonl
llmctxbench eval outputs/cloud-opsbench/canonical-v2-real-pilot/real-plan/responses.jsonl
llmctxbench export outputs/cloud-opsbench/canonical-v2-real-pilot/real-plan/evals.jsonl \
  --scorer-comparison --output outputs/cloud-opsbench/canonical-v2-real-pilot/real-export
llmctxbench metrics outputs/cloud-opsbench/canonical-v2-real-pilot/real-plan \
  --scorer-comparison --output outputs/cloud-opsbench/canonical-v2-real-pilot/real-metrics
```

## Critérios de aceitação do piloto real

- Sete trials agendados e contabilizados, sem falhas de infraestrutura, schema,
  overflow ou interrupções pendentes; diagnóstico entregue em cada um.
- Respostas no contrato `top_3_predictions`, com `fault_object` e `root_cause`;
  scoring CA/FA/JRA produz sete avaliações sem erro. Inspecionar parsing: zero por
  formato inválido não é aceite estrutural.
- Cada trial com ferramentas realmente consulta evidências; registrar sequência,
  argumentos, observações e erros. Uma resposta sem chamadas não valida a superfície.
- IDs de incidente correspondem à seleção; nenhuma mistura de contextos ou exposição
  de rótulos privados; inline preserva o corpus completo.
- Uso e duração reais disponíveis quando reportados; ausências permanecem indisponíveis.
  Inspecionar limites de passos, saída truncada e integridade das continuações.
- Reportar CA/FA/JRA, falhas e custo por trial. Não exigir JRA=1 para declarar integração
  funcional; diagnóstico incorreto deve ser analisado separadamente de falha do dataset.

Aptidão técnica depende desses critérios. Dois casos não validam qualidade científica,
cobertura de casos grandes, superioridade de estratégia ou métricas oficiais de trajetória.
