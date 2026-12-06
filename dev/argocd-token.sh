#!/usr/bin/env bash
# Print an API token for the read-only "mcp" account of the dev Argo CD.
# Usage: eval "$(./argocd-token.sh)"   -> sets GITOPS_MCP_ARGOCD_TOKEN and URL
set -euo pipefail

PORT=${ARGOCD_PORT:-8081}
admin_pw=$(kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d)

kubectl -n argocd port-forward svc/argocd-server "$PORT":80 >/dev/null 2>&1 &
pf=$!
trap 'kill $pf 2>/dev/null' EXIT
for _ in $(seq 1 20); do curl -fs "localhost:$PORT/api/version" >/dev/null && break; sleep 1; done

JSON="Content-Type: application/json"
admin_jwt=$(curl -fs "localhost:$PORT/api/v1/session" -H "$JSON" \
  -d "{\"username\":\"admin\",\"password\":\"$admin_pw\"}" | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')
token=$(curl -fs -X POST "localhost:$PORT/api/v1/account/mcp/token" \
  -H "$JSON" -H "Authorization: Bearer $admin_jwt" -d '{}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')

echo "export GITOPS_MCP_ARGOCD_URL=http://localhost:$PORT"
echo "export GITOPS_MCP_ARGOCD_TOKEN=$token"
