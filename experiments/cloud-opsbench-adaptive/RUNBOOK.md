# Operação

Comandos Bash a partir da raiz do repositório. Não há script que dispare todos os
experimentos. Planejar não autoriza executar providers.

## 1. Ambiente e revisão

```sh
nix develop
```

O shell Nix já configura Python e PYTHONPATH. Configure credenciais pelo mecanismo
habitual; use `config/environment.example.sh` como referência para endpoint e upstream.
Não registre tokens em arquivos versionados. O endpoint example.invalid não funciona:
substitua por URL HTTPS real alcançável pelo provider. Não iniciar deploy automaticamente.
Confirme upstream no pin 0a9faaa95371e5272c936908010bf257e455d776 e release canônica v2.
A avaliação requer upstream; ferramentas canônicas locais não o requerem.

Revise `config/base.json`: modelo provisório, saída 4.096, esforço low, janela 12,
max_steps 20. Alterações valem para planos NOVOS; preservar planos/resultados antigos.
Os braços static-inline e static-local não exigem URL nem credencial MCP. Suas
definições removem da herança os candidatos não usados e a configuração mcp_server.
Static-provider, round-robin e os adaptativos exigem CLOUD_OPSBENCH_MCP_URL e
CLOUD_OPSBENCH_AUTHORIZATION já no planejamento, conforme o contrato atual.

## 2. Validar offline

```sh
python experiments/cloud-opsbench-adaptive/scripts/validate.py
```

O verificador usa endpoint inválido e token fictício apenas no processo de validação,
cria e remove um plano temporário e não executa modelo, avaliação ou transporte.
Para reproduzir seleção em destino novo:

```sh
python experiments/cloud-opsbench-adaptive/scripts/prepare.py --destination /tmp/cloudops-study-reproduction
```

O perfil histórico original deve existir. O script recusa sobrescrever destinos.
Os caminhos extends variam com o destino; comparar seleção/requests e políticas,
não hashes de bytes de arquivos com caminhos diferentes.

## 3. Calibração, um braço por vez

```sh
llmctxbench plan experiments/cloud-opsbench-adaptive/prepared/definitions/calibration--static-inline.json --output experiments/cloud-opsbench-adaptive/runs/calibration--static-inline
```

Revise plano e custo esperado antes do próximo comando. Somente após autorização de
execução paga:

```sh
llmctxbench execute experiments/cloud-opsbench-adaptive/runs/calibration--static-inline/adaptive-plan.json
llmctxbench status experiments/cloud-opsbench-adaptive/runs/calibration--static-inline
llmctxbench eval experiments/cloud-opsbench-adaptive/runs/calibration--static-inline/responses.jsonl
llmctxbench export experiments/cloud-opsbench-adaptive/runs/calibration--static-inline/evals.jsonl
llmctxbench metrics experiments/cloud-opsbench-adaptive/runs/calibration--static-inline
```

Repetir manualmente substituindo static-inline por static-local e static-provider.
Uma configuração completa contém 12 investigações; uma autorização para um pequeno
sublote requer preparar uma definição de calibração separada com esse subconjunto.
Não usar seletores para cortar um plano adaptativo: a ordem congelada é parte do estudo.

Inspecionar uso completo, falhas, overflow, latência, cache, execução de ferramentas
e parsing. JRA baixo não é falha estrutural; erro de autenticação/schema/implantação
exige interromper e diagnosticar. Não remover overflow do denominador.
Estimar custos com preços atuais do modelo confirmado e consumo medido, incluindo
retries e infraestrutura. Uma média estimada não é teto de gasto.

## 4. Primeiro piloto

Após calibração e revisão de parâmetros, começar com `mixed-s391`, seis braços:
static-inline, static-local, static-provider, round-robin, adaptive-tokens,
adaptive-latency. Exemplo de planejamento:

```sh
llmctxbench plan experiments/cloud-opsbench-adaptive/prepared/definitions/mixed-s391--adaptive-tokens.json --output experiments/cloud-opsbench-adaptive/runs/mixed-s391--adaptive-tokens
```

Execute/eval/export/metrics seguem os mesmos caminhos do exemplo anterior. Cada
braço tem 24 requests. Usar novos diretórios se houver alteração ou nova repetição.
Não executar dois braços concorrentemente ao comparar latência sem protocolo próprio.
A matriz completa inclui rising/recovery e seeds 392/393; execução é opcional e
posterior ao gate do primeiro piloto. A lista de arquivos não é autorização de gasto.

## 5. Retomada e análise

`status` primeiro; retomada normal usa o mesmo comando execute e plano congelado.
Não usar force ou retry-uncertain automaticamente: inspecionar tentativas incertas.
Registrar interrupções, versões, horários, implantação e decisões em um registro local
junto aos resultados. Não editar o plano para contornar fingerprint incompatível.

Usar metrics/export existentes; o plano de análise em DESIGN.md define comparações
entre braços e métricas adicionais de prazo/orçamento. Este pacote não implementa
um novo agregador nem valida paridade das métricas oficiais de trajetória.
Não executar os planos temporários produzidos na validação offline.
