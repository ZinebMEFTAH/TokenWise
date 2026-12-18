#!/usr/bin/env bash
# Demo of the event-driven part. Stops the usage-service, asks a few questions through
# the Istio entry point, shows the events piling up in Redis, then restarts the
# consumer and shows it catching up.
#
# Usage:  TOKENWISE_KEY=tw_... Project/k8s/events-demo.sh
#         (with kubectl -n istio-system port-forward deployment/istio-ingressgateway 31380:8080)
set -euo pipefail
NS=tokenwise
: "${TOKENWISE_KEY:?set TOKENWISE_KEY to a team key}"

queue_length() { kubectl -n "$NS" exec deploy/redis -c redis -- redis-cli LLEN tokenwise:events; }
usage() {
  curl -s localhost:31380/tokenwise/usage -H "X-API-Key: $TOKENWISE_KEY" \
    | python3 -c "import sys,json; t=json.load(sys.stdin)['total']; print(f\"{t['questions']} questions, {t['cache_hits']} from the cache\")"
}

echo "1. Usage before:                 $(usage)"
kubectl -n "$NS" scale deploy/usage-service --replicas=0 >/dev/null
kubectl -n "$NS" wait --for=delete pod -l app=usage-service --timeout=120s >/dev/null 2>&1 || true
echo "2. usage-service stopped"

for question in "How do I reset my password?" "Comment suivre mon colis ?" "How do I reset my password?" "Do you deliver on Sundays?" "Comment suivre mon colis ?"; do
  curl -s -o /dev/null localhost:31380/tokenwise/answer -H "X-API-Key: $TOKENWISE_KEY" \
    -H 'Content-Type: application/json' -d "{\"question\":\"$question\"}"
done
echo "3. 5 questions answered, events waiting in Redis: $(queue_length)"

kubectl -n "$NS" scale deploy/usage-service --replicas=1 >/dev/null
kubectl -n "$NS" rollout status deploy/usage-service --timeout=180s >/dev/null
sleep 5
echo "4. usage-service restarted, events waiting in Redis: $(queue_length)"
echo "5. Usage after:                  $(usage)"
