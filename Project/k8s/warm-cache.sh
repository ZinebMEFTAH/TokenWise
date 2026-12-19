#!/usr/bin/env bash
# Fills the cache with the answers of faq/faq.json, so it is useful from the first question.
# You can run it again, the answers already in the cache are skipped.
#
# Usage:  Project/k8s/warm-cache.sh
set -euo pipefail

FAQ_DIR="$(cd "$(dirname "$0")" && pwd)/../faq"

kubectl -n tokenwise exec -i deploy/cache-service -c cache-service -- \
  python -c "$(cat "$FAQ_DIR/warm_cache.py")" < "$FAQ_DIR/faq.json"
