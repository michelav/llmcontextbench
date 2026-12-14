# Desenho experimental

## Braços

| ID | Política | Finalidade |
|---|---|---|
| static-inline | static: inline | Baseline fixa |
| static-local | static: local | Baseline fixa |
| static-provider | static: provider | Baseline fixa |
| round-robin | inline → local → provider | Variação sem feedback |
| adaptive-tokens | min_signal: média de total_tokens | Linha de consumo |
| adaptive-latency | min_signal: média de latency_ms | Linha de tempo |

Todos usam o workflow adaptativo, uma decisão e uma tentativa por request. Retries
internos do provider são distintos e precisam ser contabilizados. Nenhum assessor
online acessa JRA ou oracle. A avaliação posterior usa o scorer determinístico oficial.

Cada braço estático declara somente o candidato selecionado. Inline e local também
removem mcp_server da herança, dispensando variáveis MCP no planejamento e execução.
Round-robin e as duas políticas adaptativas mantêm os três candidatos. Isso não
altera workload, modelo ou a decisão fixa das baselines; apenas elimina dependências
operacionais não utilizadas. Definições atualizadas exigem planos novos.

Janela inicial: últimos 12 requests globais, deslizante; `min_samples=2`. A política
explora o primeiro candidato, na ordem declarada, que não tenha duas observações na
janela. Após explorar, seleciona a menor média disponível entre candidatos. A janela
é aplicada ANTES do filtro por candidato: não significa 12 observações por candidato.
Ao envelhecerem observações, há nova exploração. Ordem inicial inline/local/provider
é fixa e comum às duas linhas; seu efeito exige análise de sensibilidade antes de
conclusões fortes. As primeiras decisões e exploração entram nos custos e resultados.

Observações de falha também contam na exploração. Valores ausentes são tratados pela
política existente, não convertidos para zero; médias disponíveis podem ignorar valores
ausentes. Uma falha com duração baixa pode atrair a política de latência: analisar
falhas e cobertura, não interpretar essa seleção como ganho de atendimento.

Os parâmetros são provisórios para calibração. Se forem ajustados após o piloto,
o piloto passa a ser desenvolvimento e uma amostra nova é necessária para confirmação.

## População e seleção

Release suite-canonical-full-v2: 754 incidentes. O preparador usa somente ID, sistema
e initialContentBytes do perfil histórico; não usa categoria de falha, oracle ou
resultado diagnóstico. Proveniência completa e hash do perfil ficam em selection.json.
Esse tamanho é proxy histórico para estratificação, não contagem atual de tokens.

Por sistema, ordenar por tamanho e ID, dividir em três faixas de igual quantidade.
Em cada faixa, ordenar por SHA-256 de seed 391, sistema, faixa e ID; selecionar dois
incidentes para calibração e quatro para teste. Resultam 12 para calibração e 24 para
piloto, disjuntos; seis/doze por sistema respectivamente. Balanceamento por sistema
não representa a distribuição original de 550/204 nem a de produção.

Workloads de teste usam os MESMOS 24 incidentes, sem repetição dentro da sequência:

- mixed: permutação determinística dos 24 IDs.
- rising: ordenar a amostra inteira por tamanho, formar três blocos de oito,
permutar dentro de cada bloco; pequeno → médio → grande.
- recovery: quatro pequenos + quatro médios; oito grandes; quatro pequenos + quatro
médios restantes. Os rótulos representam tamanho, não criticidade nem latência medida.

Seeds 391, 392 e 393 alteram a ordem, não a amostra. Portanto NÃO são três amostras
independentes de incidentes. Cenários são artificiais e testam sensibilidade temporal;
não equivalem a uma reconstrução de chegadas reais. Criticidade não é inferida do tamanho.

As definições enviam apenas requestId, taskId e instanceId ao workload. Metadados de
seleção permanecem fora dos sinais online. Não remover casos por overflow previsto.

## Escala progressiva

1. Calibração: 12 × três estáticas = 36 requests, novos planos por braço.
2. Piloto mínimo: mixed, seed 391, 24 × seis braços = 144 requests.
3. Extensão exploratória: três cenários × três seeds × 24 × seis = 1.296 requests.
O piloto mínimo está incluído nesse total, não é um lote extra.
4. Estudo confirmatório: população, repetições e poder estatístico ainda não fixados.

Executar cada trajetória sequencialmente, com estado inicial vazio. Balancear ordem
dos braços por seed: seed 391 na ordem da tabela; seed 392 iniciar no terceiro braço;
seed 393 no quinto, completando ciclicamente. Aplicar o mesmo procedimento por cenário.
Registrar horários, cache, implantação e incidentes operacionais. Isso reduz mas não
elimina efeito da ordem; comparar condições de cache em vez de presumir cache frio.

## Controles e limites

Mesmos modelo, prompts do dataset, superfície diagnostic para ferramentas e full
para inline. max_steps=20 limita rodadas de funções locais; não limita chamadas
internas de MCP provider. Registrar budgets efetivos e não declarar equivalência.
Nenhuma quota monetária, de tokens, prazo ou janela real de cinco horas é imposta.
latency_ms representa duração de execução do request, não espera em fila.

MCP provider exige endpoint alcançável pelo provider, com mesma release e superfície.
Não confundir efeito de rede com todo o efeito da orquestração. Modelo alias, endpoint,
código e release precisam ser registrados; se revisão imutável não estiver disponível,
explicitar a limitação. Medir overhead e custo de exploração, não descontá-los do ganho.

## Plano de análise

Linha consumo: tokens por request e por diagnóstico correto; entrega e JRA separados.
Linha tempo: duração média, mediana e p95; diagnósticos corretos dentro de prazo T,
sobre TODOS os requests agendados. Com 24 requests, p95 é instável e exploratório.
Escolher T e margem aceitável de qualidade usando calibração e requisito operacional,
antes de avaliar teste. Se correto=0, razão por diagnóstico é indefinida, não zero.

Em ambas: CA/FA/JRA nas respostas avaliadas, cobertura de avaliação, entrega, falhas
por categoria, retries, decisões por posição, tokens reportados/ausentes, cache,
custo monetário estimado separadamente e duração/overhead com proveniência.
Scoring é offline e determinístico; não há juiz LLM.

Pode-se calcular retrospectivamente o prefixo concluído dentro de orçamento B de
tokens ou tempo acumulado. Excluir o request que cruza B do conjunto entregue dentro
do limite, reportando seu excesso. Uso desconhecido impede uma conclusão exata.
Não é enforcement nem simulação de fila/prazo operacional. Registrar B antes do teste.

Comparar com TODAS as estáticas e round-robin, inclusive a melhor estática escolhida
na calibração. Falhas baratas/rápidas não contam como sucesso. Reportar por sistema,
cenário e seed; não tratar requests ou seeds da mesma amostra como independentes.
Para confirmação, usar episódios pareados e inferência que preserve dependência
temporal. Três seeds e 24 incidentes não demonstram generalização ou poder adequado.
A hipótese pode ser rejeitada se uma estática dominar ou o overhead anular ganhos.

## Decisões antes da execução paga

Confirmar modelo e capacidade; endpoint e revisão implantada; cenário inicial;
estimativa de gasto por lote e autorização; limites de saída/rodadas/timeouts/retries
efetivos. Antes da confirmação: prazo T, orçamento analítico B, margem de qualidade,
janela, exploração, população e repetições. A calibração não deve ajustar políticas
com resultados da amostra de teste. Não usar force/retry-uncertain automaticamente.
