#!/usr/bin/env bash
# Shows what the read-only "developer" account (rbac.yaml) may and may not do.
# Uses impersonation (--as): the API server answers exactly as it would for that account.
#
# Usage:  Project/k8s/rbac-check.sh
set -uo pipefail
NS=tokenwise
DEV=system:serviceaccount:$NS:developer
FAILED=0

check() {  # expected (yes/no), description, kubectl auth can-i arguments...
  local expected=$1 desc=$2; shift 2
  local got; got=$(kubectl auth can-i "$@" --as="$DEV" 2>/dev/null)
  local mark="OK"; [ "$got" = "$expected" ] || { mark="UNEXPECTED"; FAILED=$((FAILED+1)); }
  printf "%-44s expected %-3s got %-3s %s\n" "$desc" "$expected" "$got" "$mark"
}

echo "== kubectl auth can-i, as the developer account"
check yes "see the pods"                       get pods -n $NS
check yes "read a pod's logs"                  get pods --subresource=log -n $NS
check yes "see the deployments"                list deployments -n $NS
check yes "see the Istio routes"               list virtualservices.networking.istio.io -n $NS
check no  "delete a pod"                       delete pods -n $NS
check no  "delete a deployment"                delete deployments -n $NS
check no  "scale / change a deployment"        patch deployments -n $NS
check no  "read the Secrets (DB password)"     get secrets -n $NS
check no  "open a shell in a pod (exec)"       create pods --subresource=exec -n $NS
check no  "change the Istio security rules"    delete authorizationpolicies.security.istio.io -n $NS
check no  "see another namespace"              get pods -n istio-system
check no  "see the cluster nodes"              list nodes

echo
echo "== real commands, as the developer account"
echo "\$ kubectl get pods -n $NS"
kubectl get pods -n $NS --as="$DEV" 2>&1 | head -4
echo "\$ kubectl delete deployment gateway -n $NS"
kubectl delete deployment gateway -n $NS --as="$DEV" --dry-run=server 2>&1 | head -1
echo "\$ kubectl get secret postgres-secret -n $NS"
kubectl get secret postgres-secret -n $NS --as="$DEV" 2>&1 | head -1

# Fails only if a permission is not the expected one (the Forbidden errors above are wanted)
exit $FAILED
