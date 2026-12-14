#!/usr/bin/env bash
# Prints the admin key (read-only view of every team in the frontend / GET /admin/usage).
# Needs the right to read Secrets in the tokenwise namespace: the read-only "developer"
# account of rbac.yaml cannot run it.
#
# Usage:  Project/k8s/admin-key.sh
set -euo pipefail
kubectl -n tokenwise get secret admin-secret -o jsonpath='{.data.ADMIN_API_KEY}' | base64 -d
echo
