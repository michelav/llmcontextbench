# Validação da preparação — 2026-12-11

Comando executado no ambiente já disponível, sem instalação de dependências:

```sh
PYTHONPATH=src .venv/bin/python experiments/cloud-opsbench-adaptive/scripts/validate.py
```

Resultado: PASS.

- 57 definições carregadas pelo schema real do workflow adaptativo.
- Referências e parâmetros de todas as políticas resolvidos pela implementação real.
- Checksums dos arquivos preparados conferidos.
- Calibração de 12 IDs e piloto de 24 IDs sem sobreposição.
- Mesmos requests e ordem entre todos os braços de cada workload/seed.
- Nenhum label de seleção nos requests; destinos de saída distintos.
- Um plano real de 24 requests, mixed-s391/adaptive-tokens, gerado offline via
  AdaptiveWorkflow.plan, incluindo validação dos três candidatos e serviços locais
  dos incidentes. Diretório temporário removido após validação.
- Endpoint example.invalid e token fictício no processo de validação; nenhum
  execute/eval, transporte MCP ou modelo foi chamado.

O preparador também foi executado em diretório temporário novo. Seleção, proveniência,
requests e 57 definições foram reproduzidos identicamente, exceto os caminhos relativos
extends para a base, que naturalmente variam com o destino.

A primeira validação revelou campos de tracing exclusivos do benchmark; a base foi
corrigida para enabled/writeFiles, aceitos pelo schema adaptativo, e validada novamente.
`git diff --check` passou.

Limites: não foi testada conectividade real, disponibilidade do modelo, credenciais,
qualidade das respostas, preço, paridade de transporte ou execução adaptativa real.
O perfil de seleção é histórico e não valida tamanho atual dos prompts ou admissão
pelo provider. O plano temporário valida preparação, não resultados experimentais.
Não foram executados testes gerais do framework: nenhum código do framework mudou.

## Correção de dependência MCP nos braços estáticos

Após falha reportada no planejamento inline, as definições estáticas passaram a
declarar somente seu candidato. Inline/local removem mcp_server por override null
na herança. O preparador reproduz a correção e os checksums foram atualizados.

Validação repetida com sucesso: 57 definições/políticas, resolução dos parâmetros
de todos os braços inline/local com ambas as variáveis MCP ausentes, planejamento
real offline dos 12 requests de calibração inline sem essas variáveis e dos 24
requests adaptativos com referências fictícias MCP. Reprodução em destino novo e
git diff --check também passaram. Nenhum provedor ou endpoint foi chamado.
