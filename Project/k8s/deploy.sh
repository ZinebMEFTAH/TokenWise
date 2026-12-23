#!/usr/bin/env bash
# Deploys the whole TokenWise stack in the "tokenwise" namespace, from the repo only.
# You can run it again: existing objects get updated and the passwords are kept.
#
# Usage (from anywhere):  Project/k8s/deploy.sh
set -euo pipefail

K8S_DIR="$(cd "$(dirname "$0")" && pwd)"
DB_DIR="$K8S_DIR/../database"
NS=tokenwise

# The model + all the services need about 7 GB, see README
# (minikube with docker: the real limit is on the container, the node shows the whole VM)
MEM_MB=$(( $(docker inspect -f '{{.HostConfig.Memory}}' minikube 2>/dev/null || echo 0) / 1024 / 1024 ))
if [ "$MEM_MB" -eq 0 ]; then
  MEM=$(kubectl get nodes -o jsonpath='{.items[0].status.capacity.memory}')
  if [[ "$MEM" == *Ki ]]; then MEM_MB=$(( ${MEM%Ki} / 1024 )); fi
fi
if [ "$MEM_MB" -gt 0 ] && [ "$MEM_MB" -lt 7000 ]; then
  echo "Warning: the cluster only has $MEM_MB MB of memory, the model needs about 7000 MB."
  echo "  Use: minikube start --memory=8192 --cpus=4  (or turn the model off, see k8s/README.md)"
fi

kubectl apply -f "$K8S_DIR/namespace.yaml"
kubectl apply -f "$K8S_DIR/serviceaccounts.yaml"
kubectl apply -f "$K8S_DIR/rbac.yaml"

# Database password, generated the first time and kept only in the cluster
if ! kubectl -n "$NS" get secret postgres-secret >/dev/null 2>&1; then
  kubectl -n "$NS" create secret generic postgres-secret \
    --from-literal=POSTGRES_USER=tokenwise \
    --from-literal=POSTGRES_DB=tokenwise \
    --from-literal=POSTGRES_PASSWORD="$(openssl rand -hex 16)"
  echo "  (random password, stored only in the cluster)"
fi

# Admin key, same idea. k8s/admin-key.sh prints it.
if ! kubectl -n "$NS" get secret admin-secret >/dev/null 2>&1; then
  kubectl -n "$NS" create secret generic admin-secret \
    --from-literal=ADMIN_API_KEY="tw_admin_$(openssl rand -hex 24)"
  echo "  (random admin key, stored only in the cluster)"
fi

# Tables come straight from database/*.sql. PostgreSQL runs them in alphabetical
# order, and only on its very first start (empty volume).
kubectl -n "$NS" create configmap postgres-init --from-file="$DB_DIR" \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl apply -f "$K8S_DIR/postgres.yaml"
kubectl apply -f "$K8S_DIR/redis.yaml"
kubectl apply -f "$K8S_DIR/llama-server.yaml"
kubectl apply -f "$K8S_DIR/inference-service.yaml"
kubectl apply -f "$K8S_DIR/cache-service.yaml"
kubectl apply -f "$K8S_DIR/gateway.yaml"
kubectl apply -f "$K8S_DIR/usage-service.yaml"
kubectl apply -f "$K8S_DIR/frontend.yaml"

"$K8S_DIR/https-cert.sh"
kubectl apply -f "$K8S_DIR/istio/gateway.yaml"

kubectl apply -f "$K8S_DIR/istio/circuit-breaker.yaml"
kubectl apply -f "$K8S_DIR/istio/security.yaml"
kubectl apply -f "$K8S_DIR/networkpolicies.yaml"

echo
echo "Deployed. Follow the start-up with:  kubectl -n $NS get pods -w"
echo "Open the entry point:  kubectl -n istio-system port-forward deployment/istio-ingressgateway 31380:8080"
echo "                      then call http://localhost:31380/tokenwise/answer"
echo "First start takes a few minutes (model download, image pulls)."
