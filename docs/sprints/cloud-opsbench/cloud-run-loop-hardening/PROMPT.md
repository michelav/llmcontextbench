> Documento histórico substituído pelas especificações independentes
> [loop local](../local-tool-loop/spec.md) e [Cloud Run](../cloud-run-lifecycle/spec.md).
> Não executar o escopo conjunto. A seção de diagnóstico 424 permanece como referência.

Leia AGENTS.md e docs/sprints/cloud-opsbench/cloud-run-loop-hardening/spec.md.
Implemente S1, depois S2, S3 e S4, uma fatia por vez, marcando tarefas somente após
validação. Não comece por ler artifacts grandes: a especificação contém os achados.

Primeiro inspecione git status: há mudanças anteriores que devem ser preservadas.
Não reverta, formate em massa ou faça commit delas. Use PYTHONPATH=src nos testes;
a .venv pode apontar para uma versão instalada antiga do pacote.

S1: o teste deve percorrer execução normal até responses.create() mockado e conferir
histórico completo na terceira rodada. Um teste de apenas duas rodadas não basta.
S2–S4: apenas stdlib, fixtures, mocks de subprocess/HTTP; nada de deploy, chamadas
pagas, remoção de recursos, instalação de dependências ou mudança de lockfiles.
O usuário executará os comandos operacionais. Não afirmar causa do 424 sem logs.

Não ampliar escopo para telemetria do servidor, renovação de tokens ou correções de
métricas. Preserve IDs e resultados históricos. Documente que a correção do histórico
exige um experimento separado para comparação válida.

Atualize worklog.md ao terminar cada fatia e usage.jsonl somente com dados disponíveis
(token_provenance=unavailable se não houver contagem). Informe arquivos alterados,
testes/resultados, limitações e próximos comandos para o operador.
