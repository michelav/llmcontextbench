# Bash. Copie para cloud-run.local.sh, edite e só então carregue com source.
# Configuração operacional sem segredos; não é um arquivo dotenv.
PROJECT_ID='SEU_PROJETO'
REGION='us-central1'
REPOSITORY='cloudops-adaptive'
SERVICE='cloudops-adaptive-mcp'
IMAGE_TAG='ESCOLHA_TAG_UNICA'
INVOKER_MEMBER='user:SEU_EMAIL'
# Para impersonação opcional, use serviceAccount:EMAIL acima.
INVOKER_SERVICE_ACCOUNT=''
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPOSITORY}/${SERVICE}:${IMAGE_TAG}"
