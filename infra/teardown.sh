#!/usr/bin/env bash
# Deletes the whole resource group (App Service plan, AI Services, Key Vault, logs). IRREVERSIBLE.
# Run after the demo to stop spending. Usage: RG=rg-cartpilot ./infra/teardown.sh
set -euo pipefail
RG="${RG:-rg-cartpilot}"
read -r -p "Delete resource group '$RG' and everything in it? Type the name to confirm: " ans
if [ "$ans" != "$RG" ]; then echo "Cancelled."; exit 1; fi
az group delete -n "$RG" --yes --no-wait
echo "Deletion started for $RG. Key Vault stays soft-deleted for 7 days (purge with: az keyvault purge -n <name>)."
