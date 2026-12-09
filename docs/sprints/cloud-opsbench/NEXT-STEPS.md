# Continuidade do Cloud-OpsBench

Handoff em 2026-12-08, baseado no commit `4c02190` e na revisão local subsequente.
Este documento orienta a continuação; não autoriza execução paga nem amplia o escopo
de alterações do framework aprovado no [plano](README.md).

## 1. Contexto mínimo para o próximo assistente

A troca para um assistente mais barato não altera o modelo dos experimentos.
Não substitua o modelo do benchmark, limites, população ou política silenciosamente.
Leia `AGENTS.md`, este documento e somente os runbooks relevantes à etapa atual.
Não trate `specs/` como plano ativo. Não reconstrua releases nem repita auditorias
completas apenas para recuperar contexto. Não crie subagentes sem solicitação.

Estado conferido:

- Branch `feat/cloud-opsbench`; árvore limpa antes deste handoff.
- CLI, adapter, escopo por incidente, funções locais e MCP HTTP implementados.
- Scoring determinístico oficial CA/FA/JRA e comparação opcional em metrics/export
  implementados. Métricas oficiais de trajetória continuam pendentes.
- Release atual: `datasets/cloud-opsbench/suite-canonical-full-v2`, 754 incidentes.
  Digest: `84f969366c1f674bd840cfbace5fe91e619ec603865e823d586bf9f3001d6257`.
- Paridade full registrada para as consultas das três operações v2; 71.572 arquivos
  reconstruídos. Isso não prova equivalência de todo o ambiente nativo.
- Perfil completo: `outputs/cloud-opsbench/canonical-v2-prompts-o200k/`.
  São 2.262 registros, três superfícies por incidente. Tokens são contagens derivadas
  do conteúdo inicial, não uso reportado pelo provedor.
- Piloto: `outputs/cloud-opsbench/canonical-v2-real-pilot/`. HTTP e modelo roteirizado
  aprovados; seis respostas por ferramentas e uma inline, com retomada verificada.
  `real-plan` e `real-inline-plan` ainda não tinham `responses.jsonl` nesta revisão.
- Os dados e relatórios são locais e ignorados pelo Git. Se ausentes em outro
  checkout, use os runbooks de reprodução; não confunda ausência com regressão.

Evidências principais, para inspeção seletiva:

- `outputs/cloud-opsbench/canonical-v2-full-validation/acceptance.json`
- `outputs/cloud-opsbench/canonical-v2-real-pilot/http-acceptance.json`
- `outputs/cloud-opsbench/canonical-v2-real-pilot/scripted-acceptance.json`
- `outputs/cloud-opsbench/canonical-v2-real-pilot/selection.json`
- [Guia do piloto real](../../../tools/cloud_opsbench/CANONICAL-V2-REAL-PILOT.md)
- [Runbook da release v2](../../../tools/cloud_opsbench/CANONICAL-V2-RUNBOOK.md)

## 2. Primeira etapa: conferência offline

Execute na raiz do repositório:

```sh
git status --short
git log -1 --oneline
nix develop
export PYTHONPATH=src
export CLOUD_OPSBENCH_UPSTREAM=/tmp/cloud-opsbench-upstream
llmctxbench --help
```

Confirme que o checkout upstream existe e corresponde ao pin
`0a9faaa95371e5272c936908010bf257e455d776`. Ajuste somente o caminho se necessário.
Use o ambiente Nix declarado: a `.venv` antiga não tinha `tiktoken` nesta revisão.
Não instale dependências nem altere lockfiles para contornar esse ambiente antigo.

Se houver mudanças desde a revisão, ou se for necessário reproduzir a checagem:

```sh
python -m pytest -q \
  tests/test_cloud_opsbench_profiling.py \
  tests/test_cloud_opsbench_canonical_v2.py \
  tests/test_cloud_opsbench_evaluation.py \
  tests/test_scorer_comparison_durations.py
```

Referência: 60 testes passaram em 7,78 s no ambiente Nix, com upstream disponível,
fora do sandbox. A tentativa anterior dentro do sandbox travou em MCP; se ocorrer,
diagnostique a restrição e solicite a execução apropriada, sem remover cobertura.
Não repita testes já aprovados sem mudança ou dúvida concreta.

Inspecione os relatórios pequenos acima e a existência dos artefatos reais.
Não carregue traces ou JSONL completos no contexto. Para respostas, agregue por
status/configuração e selecione apenas falhas ou trials necessários.

**Aceite:** ambiente correto, arquivos presentes, estado real identificado e nenhuma
confusão entre execução mock/roteirizada e execução de provedor.

## 3. Próxima entrega: piloto real de sete trials

O piloto já está preparado. Antes de chamar provedores, apresente a configuração
concreta e a estimativa de custo e obtenha autorização explícita, caso ainda não
exista na conversa. A solicitação deste handoff não é essa autorização.

O guia fixa um snapshot, seis passos por investigação e reserva de saída. Consulte
a disponibilidade e os preços atuais do provedor antes da execução. A estimativa
histórica de US$ 3,15 é um cenário sem retries, não um teto financeiro imposto.
Não substitua um snapshot indisponível automaticamente.

Não regenere os planos existentes se continuam compatíveis. Se o código ou as
definições mudaram, siga a validação de fingerprint e crie novos destinos; preserve
os artefatos antigos. Para preparação em outro destino, use os comandos do guia:
o preparador exige diretório novo e contém hipóteses fixas sobre modelo e orçamento.

Em um segundo terminal, no mesmo ambiente, inicie o servidor apenas se ainda não
houver um servidor correto na porta 8000:

```sh
python -m ctxbench.adapters.cloud_opsbench.mcp_server \
  --dataset-root datasets/cloud-opsbench/suite-canonical-full-v2 \
  --host 127.0.0.1 --port 8000
```

Se transporte ou ambiente mudaram, repita os verificadores offline conforme o guia.
Eles escrevem relatórios no diretório do piloto; use uma nova preparação se precisar
preservar a aceitação anterior. O mock padrão não suporta tool calling; use o
verificador roteirizado, não execute os trials de ferramentas com o mock padrão.

**Somente após autorização de gasto**, configure a credencial pelo mecanismo
habitual, sem gravá-la no repositório. Execute uma configuração de cada vez:

```sh
llmctxbench execute outputs/cloud-opsbench/canonical-v2-real-pilot/real-inline-plan/trials.jsonl --configuration inline
llmctxbench execute outputs/cloud-opsbench/canonical-v2-real-pilot/real-plan/trials.jsonl --configuration local
llmctxbench execute outputs/cloud-opsbench/canonical-v2-real-pilot/real-plan/trials.jsonl --configuration remote
llmctxbench execute outputs/cloud-opsbench/canonical-v2-real-pilot/real-plan/trials.jsonl --configuration local-evidence
```

Inspecione status, chamadas, erros, uso e duração após cada comando antes de seguir.
Pare diante de autenticação, schema, overflow, interrupção ou limite de passos.
Não use `--force` nem `--retry-uncertain` automaticamente. Não exclua falhas do
denominador. Uma resposta sem consulta às ferramentas não valida essa superfície.

O MCP deste piloto é HTTP mediado pelo benchmark. Não valida MCP hospedado pelo
provedor; `local_mcp` não é suportado pelo dataset.

Depois das respostas, a avaliação abaixo é determinística e não usa juiz LLM:

```sh
llmctxbench eval outputs/cloud-opsbench/canonical-v2-real-pilot/real-inline-plan/responses.jsonl
llmctxbench eval outputs/cloud-opsbench/canonical-v2-real-pilot/real-plan/responses.jsonl
llmctxbench metrics outputs/cloud-opsbench/canonical-v2-real-pilot/real-plan --scorer-comparison --output outputs/cloud-opsbench/canonical-v2-real-pilot/real-metrics
llmctxbench export outputs/cloud-opsbench/canonical-v2-real-pilot/real-plan/evals.jsonl --scorer-comparison --output outputs/cloud-opsbench/canonical-v2-real-pilot/real-export
```

Gere também metrics/export do plano inline em destinos próprios para o relatório
por trial. Não combine médias das populações como se fossem pareadas.

**Aceite:** sete trials contabilizados, sete diagnósticos entregues no formato
esperado e sete avaliações sem erro; consultas reais às ferramentas; isolamento
de incidentes; traces com argumentos/observações/erros; uso e duração com proveniência.
Zero por parsing inválido não é aceite estrutural. JRA=1 não é requisito de integração.
Registre qualidade diagnóstica separadamente das falhas de infraestrutura.

## 4. Depois do piloto: preparar o estudo comparativo

Produza definições revisáveis antes de qualquer execução maior:

1. Fixar modelo, limite de contexto, reserva, framing assumido, passos e repetições.
   Medir uso real da investigação; distinguir excesso previsto de overflow observado.
2. Definir população, sementes e ordem idênticas para políticas estáticas/adaptativas.
   Adaptar os exemplos `canonical-v2-adaptive-local.json` e
   `canonical-v2-adaptive-remote.json` em `tools/cloud_opsbench/examples/`, hoje pilotos
   mock. Não copiar IDs de dois casos como se fossem workload completo.
3. Preservar política request-blind: sinal `failed.context_overflow`, janela de um
   request e uma tentativa por request no desenho inicial. Overflow em N influencia
   N+1. Perfis offline e rótulos privados não entram na escolha online.
4. Manter casos grandes e falhas no denominador agendado. Sob as hipóteses atuais,
   517/754 casos excedem a admissão inline prevista; todos os Train-Ticket excedem.
   Excluí-los do estudo principal ou adicionar preflight muda a semântica e requer
   decisão explícita. A exclusão inline do pequeno piloto não define o estudo.
5. Validar offline fallback local e remoto separadamente, recuperação, retomada,
   ordem/contagem dos requests e comparabilidade dos exports.
6. Apresentar definições, orçamento e critérios de aceite para autorização do estudo.

**Entrega:** configurações versionadas, workload reproduzível, validação offline e
plano de análise com entrega/JRA por request agendado, JRA por resposta pontuada,
tokens, custo e duração. Dois casos mínimos não demonstram vantagem de estratégia.

## 5. Pendências independentes e fase 2

- Trajetórias: mapear traces ao avaliador oficial e validar MC, EOC, ECR, EE, Steps
  e RAR contra fixtures upstream. Confirmar efeito do catálogo canônico. Inline é
  inaplicável; traces incompletos são indisponíveis, nunca zero observado. Qualquer
  incompatibilidade que exija mudar framework ou semântica deve ser reportada antes
  da correção, conforme a regra de aprovação do plano.
- Equivalência: a auditoria nativa foi realizada, mas não provou equivalência total.
  A canônica v2 estabelece corpus comum e paridade delimitada; não declarar que
  preserva todas as semânticas ou diagnósticos possíveis do benchmark original.
- Fase 2: inline com orçamento requer política de recorte versionada, round-robin
  estável por família, limites de fontes e bytes omitidos. Testar encaixe exato,
  famílias ausentes e registro individual grande. Não antecipar recorte no piloto.
- Documentação: consolidar pendências atuais sem apagar marcos históricos. Registro
  do scorer, reconciliação HF, release full e perfil v2 já foram entregues.

## 6. Como encerrar cada etapa

Relate arquivos alterados, comandos executados, testes, novos resultados, limitações
e próximo passo concreto. Preserve releases e artefatos históricos. Não faça commits
ou alterações amplas só para encerrar a etapa. Se depender de decisão científica ou
gasto, entregue primeiro os artefatos revisáveis e descreva exatamente a decisão.
