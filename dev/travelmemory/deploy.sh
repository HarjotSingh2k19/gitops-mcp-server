#!/usr/bin/env bash
# Deploy the real TravelMemory app onto the local kind cluster.
#
#   TM_APP=../TravelMemory  TM_GITOPS=../travelmemory-eks-devsecops-gitops  dev/travelmemory/deploy.sh
#
# Source code and Helm chart are read from your two TravelMemory repositories (nothing in
# them is changed). AWS-only pieces are replaced: ECR -> locally built images,
# DocumentDB -> a MongoDB pod, Secrets Manager -> a plain Secret, DocDB CA -> empty ConfigMap.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
TM_APP="${TM_APP:-$root/../TravelMemory}"
TM_GITOPS="${TM_GITOPS:-$root/../travelmemory-eks-devsecops-gitops}"
NS=travelmemory
CLUSTER=gitops-mcp-dev

echo "app source:  $TM_APP ($(git -C "$TM_APP" rev-parse --short HEAD))"
echo "helm chart:  $TM_GITOPS/devops/helm/travelmemory ($(git -C "$TM_GITOPS" rev-parse --short HEAD))"

docker build -q -t travelmemory-backend:local "$TM_APP/backend" >/dev/null
docker build -q -t travelmemory-frontend:local "$TM_APP/frontend" >/dev/null
kind load docker-image travelmemory-backend:local travelmemory-frontend:local --name "$CLUSTER" >/dev/null

kubectl create namespace "$NS" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl apply -f "$here/mongo.yaml" >/dev/null
kubectl -n "$NS" rollout status deploy/mongo --timeout=180s >/dev/null

# What EKS gets from IRSA, the Secrets Store CSI driver and the DocDB CA bundle.
kubectl -n "$NS" create serviceaccount backend-sa --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl -n "$NS" create secret generic docdb-mongo-uri-k8s \
  --from-literal=MONGO_URI="mongodb://mongo:27017/travelmemory" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl -n "$NS" create configmap docdb-ca-cert --from-literal=global-bundle.pem="" \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null

helm template travelmemory "$TM_GITOPS/devops/helm/travelmemory" -n "$NS" -f "$here/local-values.yaml" \
  | (cd "$root" && uv run --quiet python "$here/patch_chart.py") \
  | kubectl -n "$NS" apply -f -

kubectl -n "$NS" rollout status deploy/backend --timeout=180s
kubectl -n "$NS" rollout status deploy/frontend --timeout=180s
