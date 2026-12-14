# Planejamento do estudo adaptativo

Status: desenho em discussão, 2026-12-11. Não é autorização de execução paga.

## Pacote exploratório preparado

A decisão posterior foi começar com duas linhas usando o framework atual:
`min_signal` para consumo e para latência, comparadas às três estáticas e round-robin.
O pacote executável está em [experiments/cloud-opsbench-adaptive](../../../experiments/cloud-opsbench-adaptive/README.md),
com configurações, workloads, seleção reproduzível e runbook. Seu DESIGN.md é a
referência para esta primeira etapa. As propostas de quotas temporais e políticas
por limiar abaixo permanecem como histórico de alternativas/extensões, não como
descrição das definições preparadas. Execução paga e estudo confirmatório não iniciados.

## Revisão do objetivo: utilidade sob orçamento operacional

Orientação posterior do usuário: o objetivo principal é testar se a adaptação se
justifica para provisão de contexto; identificar cenários favoráveis a cada
configuração é secundário. Uma janela de tempo com quota de tokens, por exemplo
cinco horas, deve aproximar o estudo de restrições operacionais plausíveis.
Essa orientação substitui overflow como foco principal das propostas abaixo.
Os cinco braços e contagens anteriores são um desenho preliminar, não congelado.

Hipótese revisada: uma política causal consegue entregar mais diagnósticos corretos
dentro do prazo e da quota que a melhor configuração estática viável, com overhead
aceitável. É uma hipótese falsificável; se uma configuração dominar, isso delimita
onde a adaptação não se justifica. Não escolher workloads apenas para favorecer trocas.

### Episódio e carga

- Unidade experimental proposta: episódio de cinco horas, quota B e sequência de
  chegadas iguais entre braços. Começar com janela fixa e renovação no episódio
  seguinte; quota móvel de cinco horas é outra condição, a testar posteriormente.
- Cada request é uma investigação de incidente, não uma chamada individual de
  ferramenta. Os snapshots do dataset não fornecem, por si só, um histórico real
  de chegada de incidentes: a carga será sintética e explicitamente identificada.
- Usar primeiro carga estável, depois rajadas e mudança de composição. Calibrar
  intensidade pela capacidade observada do serviço; não pressupor centenas de
  incidentes reais por equipe em cinco horas. Cenários intensos representam serviço
  compartilhado por equipes/aplicações, se essa for a interpretação escolhida.
- Definir fila, concorrência inicial de um worker, prazo por request e destino de
  requests não iniciados no fim da janela. Preservar chegadas não atendidas no
  denominador. Deadline inclui espera em fila e execução.
- Cruzar carga com quotas folgada, intermediária e restritiva definidas na calibração,
  antes do teste. Evitar escolher B apenas onde a política proposta vence.
- Não impor relação artificial entre tamanho, dificuldade e qualidade. Usar tamanho
  somente na construção offline e análise estratificada, sem labels na política.

### Baselines e política

Comparar as três estáticas sob o mesmo controlador de admissão e orçamento; incluir
uma mistura fixa sem feedback para separar o benefício da adaptação do benefício
de simplesmente usar várias configurações. Congelar a melhor estática selecionada
na calibração e mostrar também todas as estáticas no teste.

A política principal deverá selecionar entre inline, local e provider usando apenas
histórico e estado operacional: quota restante, tempo até renovação, fila e estimativas
causais de consumo/latência por candidato. Priors podem vir de calibração separada;
qualidade oficial JRA é avaliada offline, nunca consultada como oracle online.
Fixar regra, exploração, cold start, estimativas conservadoras e comportamento com
uso indisponível antes da confirmação. A política de overflow abaixo vira baseline
reativa/ablação; não representa sozinha uma política de orçamento.

Definir o recurso antes de implementar: proposta inicial de quota sintética de tokens
reportados de entrada + saída, contabilizando entrada em cache dentro da entrada,
sem somá-la duas vezes. Custo monetário é indicador separado. Não afirmar que essa
quota replica regras comerciais de agentes. Retries e chamadas internas entram na
contabilidade; uso ausente não é zero.

### Limitações atuais e extensão necessária

Inspeção de state.py, goals.py e signals.py: existem sinais de tokens/latência,
somas e metas avaliadas sobre prefixos causais. Janelas são por número de requests,
não por relógio. Metas diagnosticam violações, não impõem quota. O estado público
da política não fornece fila, chegadas ou orçamento temporal.

Portanto não há configuração JSON pronta que implemente fielmente esse cenário.
Especificar separadamente relógio/chegadas/fila, ledger de quota, reserva e conciliação
de consumo, admissão, expiração/renovação, observações operacionais e retomada.
Qualquer mudança de schema ou contrato exige desenho e migração explícitos.
Não implementar essa extensão como parte desta revisão do plano.

MCP provider pode consumir tokens internamente sem um teto total controlável pelo
cliente. Reserva estimada não garante quota rígida: escolher entre quota suave com
overshoot medido ou mecanismo verificável de limitação. Não prometer teto rígido
com base apenas em max_output_tokens ou max_steps.

### Validação em etapas e critérios

1. Calibrar custo, latência, qualidade e variabilidade nas três configurações.
2. Fazer replay em tempo virtual para explorar cargas e budgets; rotular resultados
   como simulados, com hipóteses explícitas de cache, rede e duração. Replay fixo não
   reproduz toda a interação real nem fornece contrafactuais sem medições por candidato.
3. Congelar políticas e cenários em população distinta da calibração; executar
   episódios reais selecionados para validar as conclusões, incluindo overhead e
   fila. Repetir seeds/episódios e balancear ordem dos braços.

Métrica primária proposta: diagnósticos corretos entregues no prazo por episódio.
Reportar também fração das chegadas corretamente atendidas no prazo, cobertura,
JRA condicional, violações de quota, espera, latência, tokens, custo e overhead do
controlador. Não permitir melhorar qualidade apenas descartando requests difíceis.
Comparações e intervalos devem usar episódios pareados como unidades, respeitando
dependência temporal. Quantidade de episódios depende da variância e orçamento.

Decisões ainda abertas: serviço de equipe única ou compartilhado; janela fixa ou
móvel; quota rígida ou suave; prazo de resposta; modelo; regra da política e matriz
final de cargas/budgets. A calibração antecede valores numéricos e autorização de gasto.

## Decisões e hipótese

O usuário selecionou inline, funções locais e MCP com orquestração pelo provider.
Não há orçamento fechado: calibrar custo e viabilidade antes de definir a escala.
Modelo ainda precisa ser confirmado; gpt-6-luna é a referência do piloto recente,
não uma escolha definitiva nem garantia de snapshot estável.

Pergunta principal: usar apenas resultados de requests anteriores para selecionar
provisionamento reduz custo de geração ou melhora entrega, preservando qualidade?
Avaliar também latência. Não presumir que tokens, custo e latência sejam equivalentes.

Release proposta: suite-canonical-full-v2, 754 incidentes (550 Boutique e 204
Train-Ticket). Registrar digest, pin upstream, commit do framework e revisão do
servidor. Superfície diagnostic comum às duas alternativas de ferramentas; inline
usa full. A equivalência demonstrada é delimitada pela release canônica, não pelo
ambiente nativo completo.

## Braços experimentais

Executar todos pelo workflow adaptativo, inclusive baselines estáticas, para manter
iguais os contratos de requests, estado e métricas:

| Braço | Política | Candidatos selecionáveis |
|---|---|---|
| S-inline | static | inline |
| S-local | static | local |
| S-provider | static | provider |
| A-local | window_threshold | inline e local |
| A-provider | window_threshold | inline e provider |

Comparações primárias: A-local contra S-inline/S-local e A-provider contra
S-inline/S-provider. Local versus provider é uma comparação secundária de
orquestração e infraestrutura. Não atribuir toda diferença ao transporte MCP.
Política única entre os três candidatos fica para extensão com regra explícita.

Configuração inicial proposta, reutilizando a política implementada:

```json
{
  "policy": {
    "ref": "window_threshold",
    "params": {
      "signal": "failed.context_overflow",
      "statistic": "rate",
      "scope": "system",
      "tiers": [{"upTo": 0, "select": "inline"}],
      "otherwise": "tools",
      "when_unavailable": "inline"
    }
  },
  "window": {"requests": 1, "mode": "sliding"}
}
```

`tools` aponta para local ou provider em definições distintas. Baselines usam
`{"ref":"static","params":{"candidate":"inline"}}`, substituindo o ID.
Uma decisão e uma tentativa por request; retries internos do provider devem ser
registrados separadamente. Overflow em N influencia N+1, nunca resgata N.
Após sucesso em ferramentas, a política retorna ao inline. Em blocos grandes pode
oscilar; esse comportamento é objeto de medição, não defeito a corrigir após olhar
resultados. Outros erros não equivalem a overflow.

## Workloads propostos

1. **Aceite offline:** sequências roteirizadas de sucesso, overflow, sucesso de
   ferramenta, recuperação, erro não overflow e interrupção/retomada. Verificar
   decisões, ausência de vazamento de labels e igualdade dos requests entre braços.
2. **Calibração real:** proposta de 12 incidentes, seis por sistema, distribuídos
   por faixas de tamanho inicial; três estáticas = 36 requests. Selecionar sem olhar
   labels de falha ou qualidade. Conferir limites e custo antes de autorizar o lote;
   executar em sublotes, começando pelos menores. Não reutilizar essa amostra para
   ajustar parâmetros e depois alegar confirmação independente.
3. **Piloto adaptativo:** proposta de sequência de 24 requests incluindo transições
   entre faixas de tamanho; cinco braços = 120 requests. Usar população distinta
   quando viável. Gate técnico, não demonstração de superioridade.
4. **Estudo principal:** população completa, sem reposição dentro de cada sequência,
   ordem pseudoaleatória congelada. Proposta inicial de três seeds (391, 392, 393):
   754 × 5 × 3 = 11.310 requests. Escala depende da calibração e autorização.
5. **Sensibilidade temporal, opcional:** mesma população em blocos por tamanho e
   ordem inversa, com seeds pareadas. Testar concentração e recuperação de overflow.
   É cenário construído, não distribuição natural de produção; contabilizar à parte.

O gerador existente atende à população completa sem filtros. O adapter hoje fornece
context_bytes indisponível e não expõe sistema como feature. Estratificação e blocos
devem ser preparados offline em listas explícitas, com script, seed, hash e critérios
registrados; não inventar filtros suportados nem passar perfis/rótulos à política.
Os perfis antigos precisam ser conferidos contra prompts/modelo atuais. Tamanho
previsto não é overflow observado. Nenhum caso grande é removido do estudo principal.

## Execução e controles

- Fixar modelo/revisão, parâmetros, reserva de saída, limites do provider, budgets
  locais, timeout, retries e configuração MCP antes de congelar planos.
- MCP provider não aplica max_steps do cliente: registrar limite efetivo ou
  indisponibilidade. Não declarar budgets equivalentes. Custo calibrado não é teto.
- Planejar todos os braços com os mesmos requests/ordem por seed e estado inicial
  vazio. Serializar requests de cada trajetória; não paralelizar decisões dependentes.
- Balancear a ordem de execução dos braços entre repetições e registrar condições
  de cache, aquecimento e infraestrutura. Não presumir cache frio: o piloto recente
  contém tokens em cache. Não comparar latência isolada sem esses controles.
- Preparar scorer/upstream, credenciais externas e servidor já implantado. Registrar
  identidade e saúde da implantação; não automatizar deploy como parte do experimento.
- Usar plan → execute → eval → export → metrics; status entre etapas. Preservar
  artefatos, IDs e histórico de tentativas. Retomada normal não deve duplicar requests.
- Não usar force/retry-uncertain automaticamente. Parar o lote por autenticação,
  incompatibilidade de schema, falha sistêmica de transporte ou gasto inesperado;
  overflow esperado permanece como resultado. Registrar interrupção e regra de retomada.

Exemplo de forma operacional atual, com definições ainda a materializar:

```sh
llmctxbench plan study/a-local-seed391.json --output runs/a-local-seed391
llmctxbench execute runs/a-local-seed391/adaptive-plan.json
llmctxbench status runs/a-local-seed391
llmctxbench eval runs/a-local-seed391/responses.jsonl
llmctxbench export runs/a-local-seed391/evals.jsonl
llmctxbench metrics runs/a-local-seed391
```

## Calibração financeira e análise

Medir tokens de entrada, cache, saída, chamadas, retries e duração por estratégia,
sistema e faixa de tamanho. Consultar preços e limites oficiais do modelo confirmado
antes de estimar gasto. Separar tarifas monetárias estimadas de uso reportado.
Projetar custo por braço com intervalo de cenários; logs de respostas finais não
substituem histórico completo de tentativas. Avaliação CA/FA/JRA é determinística,
sem juiz LLM, mas há custos de infraestrutura a registrar separadamente.

Reportar entrega/request agendado, diagnóstico correto entregue/request agendado,
CA/FA/JRA nas respostas pontuadas, cobertura de avaliação, overflows e demais erros,
tokens/custo por request e por diagnóstico correto, latência e trocas de candidato.
Falha de entrega não recebe score individual zero: contribui como ausência de
diagnóstico correto no indicador composto de entrega. Valor indisponível não vira zero.

Comparar trajetórias pareadas por workload/seed, com resultados por sistema e
intervalos que respeitem dependência temporal (por exemplo bootstrap por blocos).
Três seeds são ponto inicial, não justificativa de poder estatístico. Definir margem
de não inferioridade de qualidade e métrica primária antes da fase confirmatória;
não escolher a margem após observar resultados. Métricas oficiais de trajetória
permanecem fora das conclusões até validar sua paridade.

## Próximas decisões e entregas

Confirmar modelo e parâmetros; aprovar tamanho do lote de calibração e teto por lote
após estimativa; escolher métrica primária/margem; materializar definições e workloads
revisáveis; validar offline; somente então autorizar execução paga. A sprint futura
de [usabilidade](../workflow-usability/README.md) não é pré-requisito deste estudo.
