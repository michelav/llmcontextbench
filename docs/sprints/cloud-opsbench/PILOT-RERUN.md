# Reexecutar o piloto após ajuste de prompts e ferramentas

Para novos experimentos adaptativos, use o [guia operacional consolidado](../../../experiments/cloud-opsbench-adaptive/RUNBOOK.md).
Este documento mantém o protocolo específico do rerun histórico.

Este roteiro prepara uma nova rodada com a implementação e instruções atuais. Os
resultados anteriores ficam preservados em `canonical-v2-real-pilot/`. A nova rodada
usa os mesmos incidentes, modelo, candidatos e `max_steps=6`; portanto continua sendo
uma repetição comparável do piloto com prompt/catalogo atualizados, não um estudo novo.

## Ambiente e preparação

No terminal Fish a partir da raiz do repositório, deixe a chave disponível antes de
iniciar `nix develop`. Não escreva o segredo nos arquivos nem o envie no chat:

```fish
cd /home/michel/repos/doutorado/llmcontextbench
nix develop -C $SHELL
set -gx OPENAI_API_KEY (read -s -P 'OpenAI API key: ')
set -gx PYTHONPATH src
set -gx CLOUD_OPSBENCH_UPSTREAM /tmp/cloud-opsbench-upstream
```

O checkout upstream deve permanecer no pin `0a9faaa95371e5272c936908010bf257e455d776`.
Confirme a chave sem exibi-la:

```fish
test -n "$OPENAI_API_KEY"; and echo 'chave disponível'; or echo 'chave ausente'
```

Para esta rodada, os arquivos de definição existentes são a fonte dos mesmos IDs,
modelo e limites. Gere planos novos para que o fingerprint inclua o prompt atual.
Use um destino novo:

```fish
llmctxbench plan outputs/cloud-opsbench/canonical-v2-real-pilot/experiment.json \
  --output outputs/cloud-opsbench/canonical-v2-prompt-rerun/real-plan
llmctxbench plan outputs/cloud-opsbench/canonical-v2-real-pilot/experiment-inline.json \
  --output outputs/cloud-opsbench/canonical-v2-prompt-rerun/real-inline-plan
```

Confirme no `resolved.json` que o modelo segue `gpt-5.4-nano-2026-03-17`, candidatos
e superfícies correspondem ao plano e cada execução por ferramentas conserva
`max_steps=6`. O modelo está marcado deprecated pelo provedor; pare se não estiver
disponível. Não troque o snapshot sem decisão explícita. A estimativa histórica de
US$ 3,15 para até 37 chamadas não é teto de cobrança.

## Servidor MCP

Abra um segundo terminal Fish com o mesmo ambiente e mantenha o processo em execução:

```fish
cd /home/michel/repos/doutorado/llmcontextbench
nix develop -C $SHELL
set -gx PYTHONPATH src
python -m ctxbench.adapters.cloud_opsbench.mcp_server \
  --dataset-root datasets/cloud-opsbench/suite-canonical-full-v2 \
  --host 127.0.0.1 --port 8000
```

Não inicie uma segunda cópia se a porta já estiver ocupada. A configuração `remote`
usa `http://127.0.0.1:8000`; o modelo chama a ferramenta via runtime e o runtime é
quem envia a chamada MCP ao servidor.

## Execução por etapas

Execute primeiro somente o trial inline, confira o status e o uso reportado:

```fish
llmctxbench execute outputs/cloud-opsbench/canonical-v2-prompt-rerun/real-inline-plan/trials.jsonl --configuration inline
llmctxbench status outputs/cloud-opsbench/canonical-v2-prompt-rerun/real-inline-plan
```

Depois rode as superfícies de ferramentas separadamente. Os IDs de configuração
`local`/`local-evidence` não funcionam com `--configuration` nos trials atuais por
causa de um defeito no seletor; `--strategy` e `--surface` correspondem a campos
presentes no nível superior do trial:

```fish
llmctxbench execute outputs/cloud-opsbench/canonical-v2-prompt-rerun/real-plan/trials.jsonl --strategy local_function --surface diagnostic
llmctxbench status outputs/cloud-opsbench/canonical-v2-prompt-rerun/real-plan
llmctxbench execute outputs/cloud-opsbench/canonical-v2-prompt-rerun/real-plan/trials.jsonl --strategy remote_mcp --surface diagnostic
llmctxbench status outputs/cloud-opsbench/canonical-v2-prompt-rerun/real-plan
llmctxbench execute outputs/cloud-opsbench/canonical-v2-prompt-rerun/real-plan/trials.jsonl --strategy local_function --surface evidence
llmctxbench status outputs/cloud-opsbench/canonical-v2-prompt-rerun/real-plan
```

Se qualquer execução exceder seis passos, pare e registre o resultado. Não use
`--force`, `--retry-uncertain` nem aumente o limite automaticamente: isso pode gerar
novas cobranças ou mudar o experimento. Para continuar após falhas, inspecione o
trace correspondente e decida antes de repetir. O modelo pode emitir chamadas MCP
inválidas; confira nomes/argumentos e as respostas do servidor no trace.

## Avaliação e encerramento

Após todas as respostas, avalie deterministicamente com o scorer Cloud-OpsBench:

```fish
llmctxbench eval outputs/cloud-opsbench/canonical-v2-prompt-rerun/real-inline-plan/responses.jsonl
llmctxbench eval outputs/cloud-opsbench/canonical-v2-prompt-rerun/real-plan/responses.jsonl
llmctxbench status outputs/cloud-opsbench/canonical-v2-prompt-rerun/real-inline-plan
llmctxbench status outputs/cloud-opsbench/canonical-v2-prompt-rerun/real-plan
```

Confirme que execuções bem-sucedidas têm avaliação `evaluated`; `skipped` após erro
de execução não é nota zero. Relate CA/FA/JRA apenas para respostas avaliadas, além
da taxa de entrega sobre os trials agendados. Não compare inline Boutique com médias
dos dois sistemas como população pareada. Preserve respostas, traces e exports para
comparar essa versão do prompt com o piloto anterior.

Critério técnico: sete trials contabilizados, respostas estruturadas, três superfícies
de ferramenta realmente consultadas, chamadas sem mistura de incidentes, traces
inspecionáveis e avaliações sem erro de infraestrutura. Falhas diagnósticas são
resultados do modelo, não falhas de integração. Esta amostra não sustenta conclusão
de qualidade média ou superioridade de estratégia.
