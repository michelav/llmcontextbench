# Cloud-OpsBench: adaptação orientada a consumo e latência

Estado: pacote experimental exploratório preparado em 2026-12-11. Nenhuma execução
paga foi realizada na preparação. Não é uma configuração confirmatória congelada.

Guia operacional principal: [RUNBOOK.md](RUNBOOK.md), com `.env`, configurações sugeridas,
comandos adaptativos e ciclo completo do MCP no Gcloud.

## Pergunta

Usar resultados anteriores para selecionar provisão de contexto traz benefício
comparado à melhor configuração fixa e à alternância sem feedback?

Duas linhas compartilham dados e baselines: minimizar tokens e minimizar latência.
Qualidade e entrega são critérios de avaliação, não restrições garantidas pela política.
Não se assume que uma estratégia será superior nem que adaptação necessariamente vencerá.

## Conteúdo

- `DESIGN.md`: hipóteses, políticas, seleção, limites e critérios de análise.
- `RUNBOOK.md`: configuração local, Cloud Run, autenticação, execução e encerramento.
- `config/.env.example`: template local do llmctxbench.
- `config/cloud-run.example.sh` e `config/cloud-run.example.fish`: templates para operações Gcloud em Bash e Fish.
- `config/base.json`: modelo, dataset, catálogo, ferramentas, tracing e janela comuns.
- `config/environment.example.sh`: referências operacionais, sem credenciais reais.
- `prepared/definitions/`: 57 definições válidas para `llmctxbench plan`.
- `prepared/workloads/`: 10 workloads explícitos herdados pelas definições.
- `prepared/selection.json`: amostras disjuntas e proveniência da seleção.
- `prepared/checksums.json`: integridade dos arquivos preparados.
- `scripts/prepare.py`: reprodução determinística em destino novo, sem providers.
- `scripts/validate.py`: checks offline e um plano temporário com os três candidatos.
- `VALIDATION.md`: verificações efetivamente realizadas e suas limitações.

Artefatos de execução ficam em `runs/` nesta pasta, ignorados pelo Git. `prepared/`
contém definições, não planos congelados nem resultados. O dataset e checkout upstream
são dependências externas grandes: não são duplicados neste pacote.

## Começo recomendado

Leia DESIGN e RUNBOOK. Confirme o modelo e o endpoint; execute a validação offline.
Prepare os três planos de calibração e revise custo/viabilidade antes de executá-los.
Depois faça somente `mixed-s391` nos seis braços. Não execute a matriz completa por
conveniência: são 1.332 investigações incluindo calibração, antes de retries internos.

Modelo inicial: `gpt-6-luna`, OpenAI, esforço low e saída máxima 4.096 tokens, conforme
piloto anterior. É uma escolha provisória editável, não confirmação de disponibilidade,
limite de contexto, preço ou snapshot imutável. Não substituir automaticamente.
