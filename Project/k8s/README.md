# Kubernetes manifests

Everything runs in the `tokenwise` namespace. Images come from Docker Hub (`zineb36/tokenwise-<service>`), built and pushed by the CI on every push to `main`.

| File | Content |
|---|---|
| `deploy.sh` | Deploys everything below, in order. Creates the database Secret (random password, once) and the `postgres-init` ConfigMap from `../database/*.sql` |
| `create-team.sh` | Creates a team and prints its API key once (only the SHA-256 hash is stored) |
| `namespace.yaml` | Namespace `tokenwise`, label `istio-injection=enabled`: every pod gets an Istio proxy (Envoy sidecar) |
| `postgres.yaml` | PostgreSQL 16 + pgvector: StatefulSet with its own volume, headless Service; tables created on first start from the `postgres-init` ConfigMap. No Istio sidecar (annotation `sidecar.istio.io/inject: "false"`) |
| `llama-server.yaml` | Local model backend: PVC `models` (2 Gi), init container that downloads the GGUF model once, llama.cpp with `-t 4` (= CPU limit), Service port 80 → 8080 |
| `inference-service.yaml` | ConfigMap `inference-config` (backend URL + model), 2 replicas, liveness `/health`, readiness `/ready`, optional Secret `llm-api-key` |
| `cache-service.yaml` | Embeddings + pgvector search, Service port 80 → 8001 |
| `gateway.yaml` | Entry point (`POST /answer` with `X-API-Key`), Service port 80 → 8000 |

## Deploy on minikube

```bash
Project/k8s/deploy.sh
kubectl -n tokenwise get pods -w          # first start: a few minutes (model download, image pulls)

Project/k8s/create-team.sh support-team 50000   # prints the API key once

kubectl -n tokenwise port-forward svc/gateway 8000:80
curl -s localhost:8000/answer -H 'X-API-Key: <key>' -H 'Content-Type: application/json' \
  -d '{"question":"How do I reset my password?"}'
```

The SQL files in `../database/` only run on the **first** start of PostgreSQL (empty volume). After changing them, reset the database:
`kubectl -n tokenwise delete statefulset postgres && kubectl -n tokenwise delete pvc postgres-storage-postgres-0`, then run `deploy.sh` again.

## Switch to API mode

```bash
kubectl -n tokenwise create secret generic llm-api-key --from-literal=LLM_API_KEY=<key>
kubectl -n tokenwise patch configmap inference-config --type merge \
  -p '{"data":{"LLM_BASE_URL":"https://api.openai.com/v1","LLM_MODEL":"<model>"}}'
kubectl -n tokenwise rollout restart deploy/inference-service
kubectl -n tokenwise scale deploy/llama-server --replicas=0   # local model no longer needed
```
