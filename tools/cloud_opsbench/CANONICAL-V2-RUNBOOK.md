# Executar e validar a release canônica v2

Execute os comandos a partir da raiz do repositório. O fluxo é offline e não chama
provedores. A v2 preserva a ordem e o texto original dos logs, incluindo timestamps,
e adiciona GetErrorLogs/GetClusterConfiguration sobre capturas públicas exportadas.

## Estado entregue

O piloto `datasets/cloud-opsbench/suite-canonical-pilot-v2` já foi construído e
verificado. O relatório aceito é
`outputs/cloud-opsbench/canonical-v2-pilot-parity.json`. A release completa
`datasets/cloud-opsbench/suite-canonical-full-v2` também foi construída e validada
nos 754 incidentes. O relatório é `outputs/cloud-opsbench/canonical-v2-full-parity.json`.
As etapas abaixo documentam a reprodução; os destinos existentes não são
sobrescritos. Para repetir, escolha novos caminhos de saída e de relatório.

Os nomes `surfaces-pilot-v2` e `surfaces-full-v2` são relatórios históricos sobre o
**dataset v1**. Eles não são releases v2 nem liberam esta conversão.

## 1. Conferir o ambiente

```sh
cd /home/michel/repos/doutorado/llmcontextbench
export PYTHONPATH=src
export CLOUD_OPSBENCH_UPSTREAM=/tmp/cloud-opsbench-upstream

test "$(git -C "$CLOUD_OPSBENCH_UPSTREAM" rev-parse HEAD)" = 0a9faaa95371e5272c936908010bf257e455d776
.venv/bin/python -c 'import yaml, mcp, jsonschema; print("Dependências disponíveis")'
test -f datasets/cloud-opsbench/native-v2/cloudopsbench.manifest.json
test -f datasets/cloud-opsbench/native-full-v1/cloudopsbench.manifest.json
df -h datasets/cloud-opsbench
```

O builder confere também que os módulos de ferramentas do checkout correspondem à
revisão fixada. Não instale dependências nem atualize o upstream para contornar uma
falha. As fontes são `native-v2` (dois incidentes) e `native-full-v1` (754).

Reserve espaço para uma nova release e staging. Os logs nativos somam cerca de
2,41 GB; a v2 substitui os logs convertidos por esses arquivos, sem duplicá-los no
contexto. Uma reconstrução piloto independente levou 2,49 segundos neste ambiente.
A estimativa anterior de 14 horas não tinha medição que a sustentasse; não a use para
planejar a execução completa. Registre o tempo real com `time`, como abaixo.

## 2. Construir o piloto em um destino novo

Não repita este comando sobre o piloto entregue: o builder recusa destinos existentes.
Para reproduzir, escolha outro diretório e use-o nas etapas seguintes. Mantenha o
mesmo `--version` se quiser comparar hashes de reconstruções independentes.

```sh
.venv/bin/python tools/cloud_opsbench/build_canonical_dataset.py \
  --source datasets/cloud-opsbench/native-v2 \
  --upstream "$CLOUD_OPSBENCH_UPSTREAM" \
  --output datasets/cloud-opsbench/suite-canonical-pilot-v2 \
  --version suite-canonical-pilot-v2 \
  --format-version 2
```

`--format-version 2` é obrigatório para produzir v2. O padrão continua sendo v1 para
preservar comandos antigos. O builder verifica o fixture Suite, transforma a
representação, reconstrói todos os arquivos via ListEvidence/ReadEvidence e publica
por rename do staging. Um erro antes da publicação não deixa uma release final
parcial. O comando não retoma conversões interrompidas.

## 3. Comparar com o executor upstream

Use um caminho de relatório novo; um relatório existente nunca é sobrescrito.

```sh
.venv/bin/python tools/cloud_opsbench/verify_canonical_v2.py \
  --source datasets/cloud-opsbench/native-v2 \
  --canonical datasets/cloud-opsbench/suite-canonical-pilot-v2 \
  --upstream "$CLOUD_OPSBENCH_UPSTREAM" \
  --output outputs/cloud-opsbench/canonical-v2-pilot-parity.json
```

Critérios de aceite:

- código de saída zero, `status: passed`, `incidents: 2`, as duas namespaces;
- logs brutos idênticos byte a byte após decodificação UTF-8;
- igualdade exata de `content` e `is_error` entre executor nativo e canônico para
  as consultas enumeradas das três ferramentas, sem reordenar ou normalizar a saída;
- todos os serviços permitidos, fontes capturadas e argumentos de GetErrorLogs do
  cache são enumerados, além de namespace/serviço inexistentes e strings vazias;
- argumentos malformados/extras são rejeitados pelo schema canônico;
- todos os arquivos são recuperáveis integralmente pela surface evidence.

O relatório contém hashes da implementação, dos datasets, de cada incidente e dos
logs. Falhas produzem `status: failed` e terminam com erro. Não prossiga se houver
qualquer divergência. A comparação usa o executor upstream como referência
independente, inclusive suas mensagens de resultado vazio ou captura ausente.

## 4. Validar runtime, MCP, exemplos e regressões

```sh
timeout 180 .venv/bin/python -m pytest -q \
  tests/test_cloud_opsbench_canonical_v2.py \
  tests/test_cloud_opsbench_surfaces.py \
  tests/test_cloud_opsbench_canonical.py \
  tests/test_cloud_opsbench.py \
  tests/test_cloud_opsbench_package.py \
  tests/test_cloud_opsbench_evaluation.py \
  tests/test_runtime_instance_scope.py \
  --junitxml=outputs/cloud-opsbench/canonical-v2-validation/pytest.xml

.venv/bin/llmctxbench plan \
  tools/cloud_opsbench/examples/canonical-v2-benchmark.json \
  --output /tmp/cloudops-canonical-v2-plan
```

Use um destino novo para cada plano. Os seis exemplos `canonical-v2-*.json` apontam
para o piloto v2 e declaram suas surfaces. Incluem benchmark misto, benchmark
Boutique com código e adaptive local/remote para diagnostic/evidence. Usam mocks;
`plan` não chama modelos. Os exemplos v1 continuam disponíveis.

MCP é testado pelo SDK sobre ASGI, incluindo A/B/A concorrente e execução adaptativa
pelo runtime normal. No sandbox deste agente houve bloqueio de threads/event loop;
a bateria passou executada fora dele. Execute os testes em seu terminal normal.
Não remova testes para contornar timeout. Rede externa/provedores reais permanecem
fora do escopo desta aceitação offline.

## 5. Construir a release completa

O builder exige o relatório piloto aceito. Verifica status, namespaces, revisão,
hashes da implementação e integridade das duas releases do piloto. Se o código ou
os dados mudarem, ele recusa o relatório antigo: repita a validação e use o novo
relatório. Não edite hashes manualmente.

```sh
time .venv/bin/python tools/cloud_opsbench/build_canonical_dataset.py \
  --source datasets/cloud-opsbench/native-full-v1 \
  --upstream "$CLOUD_OPSBENCH_UPSTREAM" \
  --output datasets/cloud-opsbench/suite-canonical-full-v2 \
  --version suite-canonical-full-v2 \
  --format-version 2 \
  --pilot-report outputs/cloud-opsbench/canonical-v2-pilot-parity.json
```

Execute em um terminal que permaneça aberto. Há progresso a cada 25 incidentes;
nenhuma alteração é feita às releases anteriores. Em caso de interrupção, confira
se existe uma release final antes de repetir. Se existir, valide-a em vez de tentar
sobrescrevê-la; investigue separadamente qualquer staging abandonado.

## 6. Validar a população completa antes de experimentar

```sh
time .venv/bin/python tools/cloud_opsbench/verify_canonical_v2.py \
  --source datasets/cloud-opsbench/native-full-v1 \
  --canonical datasets/cloud-opsbench/suite-canonical-full-v2 \
  --upstream "$CLOUD_OPSBENCH_UPSTREAM" \
  --output outputs/cloud-opsbench/canonical-v2-full-parity.json
```

Exija `status: passed`, `population: 754` e `incidents: 754`. Guarde o relatório,
`provenance/conversion.json`, código correspondente e resultado dos testes com os
experimentos. O verificador `verify_canonical_surfaces.py` antigo é específico da
representação v1; use `verify_canonical_v2.py` para v2.

## Contratos e limites

O manifesto continua no schema 2, com `evidenceMode: suite-canonical-v2`. O mapa
`canonical/<instanceId>.json` continua `caminho -> texto UTF-8`. Fonte operacional:

- `logs.raw.json`: conteúdo original completo, sem ordenar, remover prefixos ou
  separar linhas sem timestamp; substitui logs.jsonl/untimed_logs;
- `error-logs.json`: somente entradas GetErrorLogs, com valores e presença preservados;
- `cluster-configuration.json`: somente as duas chaves reconhecidas pelo handler
  original, preservando precedência e a diferença entre null e ausência;
- `diagnostic-contract.json`: namespace e serviços permitidos do contrato público
  upstream; não contém categoria real, oráculo ou rótulos de avaliação;
- `case.json`: metadados de logs atualizados para a nova fonte; os demais arquivos
  canônicos mantêm suas transformações anteriores.

Os handlers consomem exclusivamente esse mapa. Somente o builder e o verificador
offline acessam a fonte nativa. Inline e evidence podem recuperar a mesma informação.
GetRecentLogs mantém o limite original de 50 entradas não vazias por fonte, com os
cabeçalhos originais; o histórico completo continua disponível por evidence.

Os serviços permitidos para logs continuam no contrato para validação do servidor,
mas não são enviados como enum nos schemas MCP. Quando precisar escolher um serviço,
o modelo deve descobri-lo pela ferramenta `GetResources(resource_type="services")`
no namespace do incidente e usar o valor exato da coluna `NAME`. O servidor mantém
a validação upstream e pode devolver os nomes aceitos em uma resposta de erro.

As três ferramentas v2 retornam o texto nativo, incluindo a representação Python
usada pelo executor para listas/dicionários e as mensagens de ausência. Elas não
retornam o envelope JSON usado pelas outras operações diagnósticas. O schema
canônico rejeita argumentos malformados/extras; o executor original pode filtrá-los
ou convertê-los. Essa diferença é explícita e não faz parte da igualdade de entradas
bem tipadas. As demais ferramentas, métricas de trajetória e qualidade de modelos
mantêm suas limitações anteriores. Não foi demonstrada equivalência de todo o estudo.

A v1 conserva seu catálogo e sua projeção de logs. Trials/responses/evals, IDs,
scoring CA/FA/JRA e código genérico do framework não mudam. Use planos novos para v2;
resultados v1 não devem ser renomeados ou combinados silenciosamente com v2.

## Aceitação desta preparação

O piloto final passou com 205 arquivos reconstruídos integralmente, 64 observações
GetRecentLogs, 64 GetErrorLogs, 2 GetClusterConfiguration e 8 checks de argumentos.
A bateria final passou com **115 testes, zero falhas e zero skips**. Uma reconstrução
independente produziu o mesmo digest:
`1081f1d141fb3e18cc4c53c77292d22e49e40d8a6678c4b519939672b6fc015f`.

O guard do build full aceitou o relatório atual. A pré-checagem encontrou os arquivos
de entrada dos 754 incidentes; o digest da release canônica full v1 continua
`592553187cf4cf912e40a29fab37750e93f292c016539743e30764e3bdbc4c5c`.
Relatórios finais: `outputs/cloud-opsbench/canonical-v2-pilot-parity.json` e
`outputs/cloud-opsbench/canonical-v2-validation/{pytest.xml,acceptance.json}`.
O relatório `canonical-v2-pilot-parity-initial.json` e o diretório
`canonical-v2-initial-pilot` foram arquivados antes da proveniência final; não os use
para liberar a conversão.

## Resultado da conversão completa

A execução full passou nos 754 incidentes: 18.246 observações GetRecentLogs,
18.246 GetErrorLogs e 754 GetClusterConfiguration iguais ao executor original,
3.016 checks de schema e 71.572 arquivos reconstruídos integralmente por evidence.
Os logs originais foram comparados byte a byte em todos os incidentes.

Tempo medido: construção 594,53 s (9min55s), verificação independente 147,05 s
(2min27s), total 741,59 s (12min22s). A estimativa anterior para a construção era
549,62 s; o realizado ficou cerca de 8,2% acima. O processamento intermediário e a
verificação do conversor upstream foram mantidos para preservar a validação fixada.

Digest da release full v2:
`84f969366c1f674bd840cfbace5fe91e619ec603865e823d586bf9f3001d6257`.
Tempos, logs e aceitação estão em
`outputs/cloud-opsbench/canonical-v2-full-validation/`.
A validação full é local; a cobertura MCP/SDK e runtime permanece a da bateria de
115 testes do piloto. Não foram executados provedores nem métricas de trajetória.
