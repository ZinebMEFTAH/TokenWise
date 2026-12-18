#!/usr/bin/env bash
# Shows that the Istio security rules (istio/security.yaml) do their job.
# Creates two throw-away "attacker" pods, tries every call, prints expected vs got,
# then deletes the pods.
#
#   outsider : no Istio proxy (outside the mesh)  → blocked by mTLS STRICT (no answer)
#   intruder : in the mesh, but its identity has no rights → 403 from the AuthorizationPolicies
#
# Usage:  Project/k8s/security-check.sh
set -uo pipefail
NS=tokenwise
FAILED=0

kubectl -n "$NS" apply -f - >/dev/null <<'EOF'
apiVersion: v1
kind: Pod
metadata:
  name: outsider
  namespace: tokenwise
  labels:
    sidecar.istio.io/inject: "false"
spec:
  containers:
    - name: curl
      image: curlimages/curl:8.11.1
      command: ["sleep", "infinity"]
---
apiVersion: v1
kind: Pod
metadata:
  name: intruder
  namespace: tokenwise
spec:
  containers:
    - name: curl
      image: curlimages/curl:8.11.1
      command: ["sleep", "infinity"]
EOF
trap 'kubectl -n "$NS" delete pod outsider intruder --wait=false >/dev/null 2>&1' EXIT
kubectl -n "$NS" wait --for=condition=ready pod/outsider pod/intruder --timeout=180s >/dev/null

# HTTP code of a call made from a pod (000 = connection refused or reset)
from_pod() {
  kubectl -n "$NS" exec "$1" -c curl -- sh -c "curl -s -o /dev/null -m 5 -w '%{http_code}' $2 || true" 2>/dev/null
}
# Same, but from inside the gateway pod (it has Python, not curl)
from_gateway() {
  kubectl -n "$NS" exec deploy/gateway -c gateway -- python -c "
import urllib.request, urllib.error
try: print(urllib.request.urlopen('$1', timeout=5).status)
except urllib.error.HTTPError as e: print(e.code)
except Exception: print('000')" 2>/dev/null
}

check() {  # description, expected, got
  local mark="OK"; [ "$2" = "$3" ] || { mark="UNEXPECTED"; FAILED=$((FAILED+1)); }
  printf "%-50s expected %-4s got %-4s %s\n" "$1" "$2" "$3" "$mark"
}

echo "Call                                           Result"
check "outsider (no sidecar) → cache-service"        000 "$(from_pod outsider http://cache-service/health)"
check "outsider (no sidecar) → inference-service"    000 "$(from_pod outsider http://inference-service/health)"
check "intruder (no rights) → gateway, skipping ingress" 403 "$(from_pod intruder http://gateway/health)"
check "intruder (no rights) → cache-service"         403 "$(from_pod intruder http://cache-service/health)"
check "intruder (no rights) → inference-service"     403 "$(from_pod intruder http://inference-service/health)"
check "intruder (no rights) → llama-server"          403 "$(from_pod intruder http://llama-server/health)"
check "intruder (no rights) → frontend, skipping ingress" 403 "$(from_pod intruder http://frontend/)"
check "gateway → cache-service (allowed)"            200 "$(from_gateway http://cache-service/health)"
check "gateway → inference-service (allowed)"        200 "$(from_gateway http://inference-service/health)"
check "gateway → llama-server (skips a hop)"         403 "$(from_gateway http://llama-server/health)"

exit $FAILED
