#!/usr/bin/env bash
# Creates the HTTPS certificate of the entry point and stores it in the cluster.
# It is self-signed, so the browser shows a warning.
#
# Usage:  Project/k8s/https-cert.sh
set -euo pipefail

# Istio looks for the certificate in the namespace of its ingress gateway
NS=istio-system

if kubectl -n "$NS" get secret tokenwise-tls >/dev/null 2>&1; then
  echo "HTTPS certificate already there"
  exit 0
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
  -keyout "$TMP/tls.key" -out "$TMP/tls.crt" 2>/dev/null

kubectl -n "$NS" create secret tls tokenwise-tls --cert="$TMP/tls.crt" --key="$TMP/tls.key"
