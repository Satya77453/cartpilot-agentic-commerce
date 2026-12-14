#!/usr/bin/env bash
# Deploy CartPilot to Azure App Service (zip deploy) with infrastructure from main.bicep.
# Prereqs: Azure CLI logged in to the lab subscription (az login), Python 3.
# Usage:  RG=rg-cartpilot LOCATION=eastus2 SKU=B1 ./infra/deploy.sh
set -euo pipefail
cd "$(dirname "$0")/.."

RG="${RG:-rg-cartpilot}"
LOCATION="${LOCATION:-eastus2}"
PREFIX="${PREFIX:-cartpilot}"
SKU="${SKU:-B1}"
DEPLOY_MODEL="${DEPLOY_MODEL:-true}"

python3 infra/package.py

echo "==> Resource group $RG ($LOCATION)"
if ! az group show -n "$RG" >/dev/null 2>&1; then
  az group create -n "$RG" -l "$LOCATION" -o none
fi

echo "==> Deploying infrastructure (App Service $SKU, AI Services + gpt-5.4-mini, Key Vault, Log Analytics)"
az deployment group create -g "$RG" -n cartpilot -f infra/main.bicep \
  -p location="$LOCATION" namePrefix="$PREFIX" appServiceSku="$SKU" deployModel="$DEPLOY_MODEL" -o none

APP=$(az deployment group show -g "$RG" -n cartpilot --query properties.outputs.webAppName.value -o tsv)
URL=$(az deployment group show -g "$RG" -n cartpilot --query properties.outputs.webAppUrl.value -o tsv)

echo "==> Zip deploy to $APP (remote build installs requirements.txt)"
az webapp deploy -g "$RG" -n "$APP" --src-path build/app.zip --type zip -o none

echo
echo "CartPilot is deploying to: $URL"
echo "First start can take 1-3 minutes while dependencies install. Health check: $URL/healthz"
echo "Logs: az webapp log tail -g $RG -n $APP"
