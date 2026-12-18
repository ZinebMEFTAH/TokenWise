#!/usr/bin/env bash
# Shows that the NetworkPolicies (networkpolicies.yaml) are enforced: a throw-away pod
# tries to open a TCP connection to PostgreSQL and Redis, the real gateway does the same.
# Remove the policies (kubectl delete -f networkpolicies.yaml) and the intruder gets through.
#
# Usage:  Project/k8s/networkpolicy-check.sh
set -uo pipefail
NS=tokenwise
FAILED=0

kubectl -n "$NS" delete pod netpol-intruder --ignore-not-found --grace-period=1 --wait=true >/dev/null
kubectl -n "$NS" run netpol-intruder --image=redis:7.4-alpine --restart=Never \
  --labels=app=netpol-intruder,sidecar.istio.io/inject=false --command -- sleep 3600 >/dev/null
trap 'kubectl -n "$NS" delete pod netpol-intruder --grace-period=1 --wait=false >/dev/null 2>&1' EXIT
kubectl -n "$NS" wait --for=condition=ready pod/netpol-intruder --timeout=120s >/dev/null

# "open" if a TCP connection succeeds within 3 s, "blocked" otherwise
from_intruder() {
  kubectl -n "$NS" exec netpol-intruder -- sh -c "nc -z -w 3 $1 $2 && echo open || echo blocked" 2>/dev/null
}
from_gateway() {
  kubectl -n "$NS" exec deploy/gateway -c gateway -- python -c "
import socket
try: socket.create_connection(('$1', $2), timeout=3); print('open')
except OSError: print('blocked')" 2>/dev/null
}

check() {  # description, expected, got
  local mark="OK"; [ "$2" = "$3" ] || { mark="UNEXPECTED"; FAILED=$((FAILED+1)); }
  printf "%-40s expected %-8s got %-8s %s\n" "$1" "$2" "$3" "$mark"
}

check "intruder pod → postgres:5432"  blocked "$(from_intruder postgres 5432)"
check "intruder pod → redis:6379"     blocked "$(from_intruder redis 6379)"
check "gateway → postgres:5432"       open    "$(from_gateway postgres 5432)"
check "gateway → redis:6379"          open    "$(from_gateway redis 6379)"

exit $FAILED
