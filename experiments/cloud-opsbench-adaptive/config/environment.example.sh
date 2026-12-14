# Bash: copiar para environment.local.sh (ignorado), preencher e carregar com source.
# Não inserir chaves reais neste arquivo versionado.
export CLOUD_OPSBENCH_UPSTREAM='/tmp/cloud-opsbench-upstream'
export CLOUD_OPSBENCH_MCP_URL='https://example.invalid/incidents/{instance_id}/surfaces/diagnostic/mcp'
# URL completa, mantendo literalmente {instance_id}. Provider precisa alcançá-la.
# Forneça OPENAI_API_KEY e CLOUD_OPSBENCH_AUTHORIZATION por mecanismo seguro externo.
# CLOUD_OPSBENCH_AUTHORIZATION deve conter o valor completo do header (ex.: Bearer ...).
