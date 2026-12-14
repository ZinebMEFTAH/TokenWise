#!/usr/bin/env bash
# Deploy the whole TokenWise stack in the "tokenwise" namespace, from the repo only.
# Safe to run again: existing objects are updated, the database password is kept.
#
# Usage (from anywhere):  Project/k8s/deploy.sh
set -euo pipefail

K8S_DIR="$(cd "$(dirname "$0")" && pwd)"
DB_DIR="$K8S_DIR/../database"
NS=tokenwise

kubectl apply -f "$K8S_DIR/namespace.yaml"
kubectl apply -f "$K8S_DIR/serviceaccounts.yaml"
kubectl apply -f "$K8S_DIR/rbac.yaml"

# Database password: generated once, stored only in the cluster (never in Git)
if ! kubectl -n "$NS" get secret postgres-secret >/dev/null 2>&1; then
  kubectl -n "$NS" create secret generic postgres-secret \
    --from-literal=POSTGRES_USER=tokenwise \
    --from-literal=POSTGRES_DB=tokenwise \
    --from-literal=POSTGRES_PASSWORD="$(openssl rand -hex 16)"
  echo "  (random password, stored only in the cluster)"
fi

# Admin key (read-only view of every team): generated once, stored only in the cluster.
# Print it with k8s/admin-key.sh
if ! kubectl -n "$NS" get secret admin-secret >/dev/null 2>&1; then
  kubectl -n "$NS" create secret generic admin-secret \
    --from-literal=ADMIN_API_KEY="tw_admin_$(openssl rand -hex 24)"
  echo "  (random admin key, stored only in the cluster)"
fi

# Table definitions: built from database/*.sql, so the SQL files stay the only source.
# PostgreSQL runs them in alphabetical order on its first start (empty volume only).
kubectl -n "$NS" create configmap postgres-init --from-file="$DB_DIR" \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl apply -f "$K8S_DIR/postgres.yaml"
kubectl apply -f "$K8S_DIR/redis.yaml"
kubectl apply -f "$K8S_DIR/llama-server.yaml"
kubectl apply -f "$K8S_DIR/inference-service.yaml"
kubectl apply -f "$K8S_DIR/cache-service.yaml"
kubectl apply -f "$K8S_DIR/gateway.yaml"
kubectl apply -f "$K8S_DIR/usage-service.yaml"

# Istio entry point: only the gateway is exposed, under /tokenwise/
kubectl apply -f "$K8S_DIR/istio/gateway.yaml"

# Zero trust inside the namespace: mTLS STRICT + who may call whom
kubectl apply -f "$K8S_DIR/istio/security.yaml"

echo
echo "Deployed. Follow the start-up with:  kubectl -n $NS get pods -w"
echo "Open the entry point:  kubectl -n istio-system port-forward deployment/istio-ingressgateway 31380:8080"
echo "                      then call http://localhost:31380/tokenwise/answer"
echo "First start takes a few minutes (model download, image pulls)."
