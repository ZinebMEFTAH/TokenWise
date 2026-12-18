#!/usr/bin/env bash
# Prints the admin key (the one that shows every team in the console).
# You need the right to read Secrets in the namespace, so the read-only "developer"
# account from rbac.yaml cannot use it.
#
# Usage:  Project/k8s/admin-key.sh
set -euo pipefail
kubectl -n tokenwise get secret admin-secret -o jsonpath='{.data.ADMIN_API_KEY}' | base64 -d
echo
