#!/usr/bin/env bash
# Deploy Frost & Foundry to ap-south-1 (Mumbai).
#   cloud/deploy.sh backend   build, then deploy the backend stack (API, functions, table, archive)
#   cloud/deploy.sh edge      deploy the CloudFront stack in front of the backend
#   cloud/deploy.sh site      upload the built frontend and refresh index.html
#   cloud/deploy.sh all       all three, in order
# Optional environment: BUDGET_EMAIL (budget alerts), EXTRA_PARAMS (e.g. "InteractiveSlots=1 SpectatorSlots=0",
# or "ReservedConcurrency=Enabled|Disabled"; an existing stack's switch is kept when EXTRA_PARAMS omits it).
set -euo pipefail
export SAM_CLI_TELEMETRY=0
REGION=ap-south-1
BACKEND="${BACKEND_STACK:-frost-foundry}"
EDGE="${EDGE_STACK:-frost-foundry-edge}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
export PATH="$ROOT/.venv/bin:$PATH"  # sam build needs a python3.12 interpreter
step="${1:-all}"
release="$(git rev-parse --short HEAD)"
[ -n "$(git status --porcelain)" ] && release="$release-dirty"
out() { aws cloudformation describe-stacks --region "$REGION" --stack-name "$1" \
          --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text; }

if [[ "$step" == backend || "$step" == all ]]; then
  ./cloud/build.sh
  sam build --template-file cloud/template.yaml --build-dir .aws-sam/build
  params="Release=$release ${EXTRA_PARAMS:-}"
  # Keep an existing budget subscription unless a new address is given.
  if [ -z "${BUDGET_EMAIL:-}" ]; then
    BUDGET_EMAIL="$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$BACKEND" \
      --query "Stacks[0].Parameters[?ParameterKey=='BudgetEmail'].ParameterValue" --output text 2>/dev/null || true)"
    [ "$BUDGET_EMAIL" = "None" ] && BUDGET_EMAIL=""
  fi
  [ -n "${BUDGET_EMAIL:-}" ] && params="$params BudgetEmail=$BUDGET_EMAIL"
  # Keep the stack's reserved-concurrency switch unless EXTRA_PARAMS sets it.
  if [[ "${EXTRA_PARAMS:-}" != *ReservedConcurrency=* ]]; then
    reserved="$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$BACKEND" \
      --query "Stacks[0].Parameters[?ParameterKey=='ReservedConcurrency'].ParameterValue" --output text 2>/dev/null || true)"
    [[ "$reserved" == Enabled || "$reserved" == Disabled ]] && params="$params ReservedConcurrency=$reserved"
  fi
  sam deploy --template-file .aws-sam/build/template.yaml --stack-name "$BACKEND" --region "$REGION" \
    --resolve-s3 --capabilities CAPABILITY_IAM --no-confirm-changeset --no-fail-on-empty-changeset \
    --parameter-overrides $params
fi

if [[ "$step" == edge || "$step" == all ]]; then
  aws cloudformation deploy --template-file cloud/edge.yaml --stack-name "$EDGE" --region "$REGION" \
    --no-fail-on-empty-changeset \
    --parameter-overrides "ApiDomain=$(out "$BACKEND" ApiDomain)" "OriginSecret=$(out "$BACKEND" OriginSecret)"
fi

if [[ "$step" == site || "$step" == all ]]; then
  # Always upload a fresh frontend build.
  (cd frontend && npm run build >/dev/null)
  rm -rf .cloud-build/site && mkdir -p .cloud-build/site && cp -R frontend/dist/. .cloud-build/site/
  bucket="$(out "$EDGE" SiteBucketName)"
  dist="$(out "$EDGE" DistributionId)"
  # Hashed assets are immutable; everything else revalidates.
  aws s3 sync .cloud-build/site/assets "s3://$bucket/assets" --delete --cache-control "public,max-age=31536000,immutable"
  aws s3 sync .cloud-build/site "s3://$bucket" --exclude "assets/*" --cache-control "no-cache"
  aws cloudfront create-invalidation --distribution-id "$dist" --paths "/index.html" "/" --query 'Invalidation.Id' --output text
  echo "Site: $(out "$EDGE" Url)"
fi
