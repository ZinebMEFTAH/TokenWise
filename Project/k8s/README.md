# Kubernetes manifests

Everything runs in the `tokenwise` namespace. Images come from Docker Hub (`zineb36/tokenwise-<service>`), built and pushed by the CI on every push to `main`.

| File | Content |
|---|---|
| `deploy.sh` | Deploys everything below, in order. Creates the database Secret (random password, once) and the `postgres-init` ConfigMap from `../database/*.sql` |
| `create-team.sh` | Creates a team and prints its API key once (only the SHA-256 hash is stored) |
| `security-check.sh` | Proves the Istio security rules work: two throw-away attacker pods try every call, prints expected vs got |
| `rbac.yaml` | Kubernetes RBAC: read-only `developer` account (sees pods, logs, deployments, Istio config; cannot change anything, read Secrets or exec into pods) |
| `rbac-check.sh` | Shows what the `developer` account may and may not do (`kubectl auth can-i` + real commands, by impersonation) |
| `serviceaccounts.yaml` | One identity per service, no Kubernetes API token mounted (least privilege) |
| `namespace.yaml` | Namespace `tokenwise`, label `istio-injection=enabled`: every pod gets an Istio proxy (Envoy sidecar) |
| `postgres.yaml` | PostgreSQL 16 + pgvector: StatefulSet with its own volume, headless Service; tables created on first start from the `postgres-init` ConfigMap. No Istio sidecar (annotation `sidecar.istio.io/inject: "false"`) |
| `redis.yaml` | Redis 7.4: the event list between the gateway (LPUSH) and the usage-service (BRPOP). `appendonly` on a 1 Gi volume, so waiting events survive a restart. Only the gateway and the usage-service may connect |
| `llama-server.yaml` | Local model backend: PVC `models` (2 Gi), init container that downloads the GGUF model once, llama.cpp with `-t 4` (= CPU limit), Service port 80 → 8080 |
| `inference-service.yaml` | ConfigMap `inference-config` (backend URL + model), 2 replicas, liveness `/health`, readiness `/ready`, optional Secret `llm-api-key` |
| `cache-service.yaml` | Embeddings + pgvector search, Service port 80 → 8001 |
| `usage-service.yaml` | Event consumer (BRPOP on the Redis list) + per-team usage API; DB credentials from the Secret; internal only (AuthorizationPolicy: gateway) |
| `gateway.yaml` | Our gateway service (`POST /answer` with `X-API-Key`), Service port 80 → 8000 |
| `istio/security.yaml` | `PeerAuthentication` STRICT (mTLS only) + one `AuthorizationPolicy` per service: ingress → gateway → cache / inference → llama; anyone else gets 403 |
| `istio/gateway.yaml` | Istio entry point: Gateway `microservice-gateway` (port 80) + VirtualService `/tokenwise/` → gateway, timeout 60 s, retries only on connection failures. Nothing else is exposed |

## Deploy on minikube

```bash
Project/k8s/deploy.sh
kubectl -n tokenwise get pods -w          # first start: a few minutes (model download, image pulls)

Project/k8s/create-team.sh support-team 50000   # prints the API key once

# through the Istio entry point, as in the course
kubectl -n istio-system port-forward deployment/istio-ingressgateway 31380:8080
curl -s localhost:31380/tokenwise/answer -H 'X-API-Key: <key>' -H 'Content-Type: application/json' \
  -d '{"question":"How do I reset my password?"}'
```

The SQL files in `../database/` only run on the **first** start of PostgreSQL (empty volume). After changing them, reset the database:
`kubectl -n tokenwise delete statefulset postgres && kubectl -n tokenwise delete pvc postgres-storage-postgres-0`, then run `deploy.sh` again.

## Observe the mesh (Kiali)

Istio's addons, installed once per cluster (official manifests shipped with Istio):

```bash
kubectl apply -f ~/istio-1.31.1/samples/addons/prometheus.yaml -f ~/istio-1.31.1/samples/addons/kiali.yaml
kubectl -n istio-system port-forward svc/kiali 20001:20001
# open http://localhost:20001/kiali → Traffic Graph → namespace tokenwise
# Display: tick "Security" to see the mTLS padlocks, "Response time" for latencies
```

Send some traffic first (a few `/tokenwise/answer` calls), the graph only shows recent requests.

## Switch to API mode

```bash
kubectl -n tokenwise create secret generic llm-api-key --from-literal=LLM_API_KEY=<key>
kubectl -n tokenwise patch configmap inference-config --type merge \
  -p '{"data":{"LLM_BASE_URL":"https://api.openai.com/v1","LLM_MODEL":"<model>"}}'
kubectl -n tokenwise rollout restart deploy/inference-service
kubectl -n tokenwise scale deploy/llama-server --replicas=0   # local model no longer needed
```
