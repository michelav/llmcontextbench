# Fish. Copie para cloud-run.local.fish, edite e só então carregue com source.
# Configuração operacional sem segredos; não é um arquivo dotenv.
set -g PROJECT_ID 'SEU_PROJETO'
set -g REGION 'us-central1'
set -g REPOSITORY 'cloudops-adaptive'
set -g SERVICE 'cloudops-adaptive-mcp'
set -g IMAGE_TAG 'ESCOLHA_TAG_UNICA'
set -g INVOKER_MEMBER 'user:SEU_EMAIL'
# Para impersonação opcional, use serviceAccount:EMAIL acima.
set -g INVOKER_SERVICE_ACCOUNT ''
set -g IMAGE "$REGION-docker.pkg.dev/$PROJECT_ID/$REPOSITORY/$SERVICE:$IMAGE_TAG"
