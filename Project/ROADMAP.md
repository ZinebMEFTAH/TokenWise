# TokenWise: Distributed Programming project (roadmap)

> A distributed gateway in front of an LLM: it recognises a question already asked in another form (semantic cache) and returns the stored answer without calling the model; it also handles per-team API keys, quotas and usage accounting.
>
> Proposal: [docs/proposition_projet.pdf](docs/proposition_projet.pdf) (v4, 24/11/2026: support use case + pluggable model backend). Brief and slides: teacher's documents (not in the repo). Teacher: Benoît Charroux.
> Tick boxes as work gets done, and log progress at the bottom.

## Deliverables

- Code on **one GitHub repo for the binôme** (with Zineb Meftah): https://github.com/ZinebMEFTAH/TokenWise
- **Mini report** with screenshots + **individual Google Labs screenshots** for each member
- Emailed to benoit.charroux@gmail.com
- **Deadline: 4 January 2027** (moved forward from 31/01, announced 18/12).
- Grading priority: number of integrated technologies > code > features > presentation

## Status

**Subject chosen: TokenWise** (proposal v4, Nov 2026). All project code is in this `Project/` folder (per-member folders `Zineb/`, `Therence/` are for individual work). Done so far: `inference-service` (FastAPI adapter + Docker image). 

## Use case: customer support platform

The gateway is shown in front of a **customer support** service, where the same questions come back all the time in different wordings: that is where a semantic cache really pays off. The support context is only the use case, the dataset and the demo; we do **not** build a full ticketing platform.

- **Dataset with intent labels** (Banking77: ~13k banking questions / 77 intents, or Bitext Customer Support: e-commerce, intents). Ground truth for the cache: a cached answer is **correct if the original question has the same intent**.
- **Cache warm-up** from the existing FAQ: the cache is useful from day 1.
- **Only validated answers enter the cache**: a generated answer is cached after a support agent approves it (or a 👍), so a hallucinated answer is never replayed.
- **Minimal frontend**: customer chat widget + admin page (cache hit rate, cost per team, answers waiting for validation). Counts only for presentation: keep it small.

## Architecture (from the proposal)

```
App ──► Istio Gateway ──► gateway (FastAPI: API key, quota, usage log)
                              │ 1. seen before? (REST, then gRPC)
                              ├──► cache-service (FastAPI + fastembed ONNX) ──► PostgreSQL + pgvector
                              │ 2. otherwise
                              └──► inference-service (FastAPI adapter) ──► llama.cpp in-cluster (Qwen2.5-1.5B Q4)
                                                                    or external OpenAI-compatible API
        all inside Kubernetes (minikube), Istio mesh, mTLS STRICT
```

| Component | Tech |
|---|---|
| `gateway` | FastAPI, gRPC client |
| `cache-service` | FastAPI, gRPC server, fastembed (multilingual embeddings, ONNX) |
| `inference-service` | FastAPI adapter, **pluggable backend** chosen by ConfigMap (URL + model) + Secret (API key): local llama.cpp server (Qwen2.5-1.5B-Instruct Q4, draft 0.5B) or external OpenAI-compatible API (OpenAI, Mistral…) |
| Database | PostgreSQL 16 + pgvector, StatefulSet + PVC, ConfigMap + Secret |
| Mesh | Istio Gateway, VirtualService, DestinationRule, PeerAuthentication, AuthorizationPolicy |

Split: **AI part** (cache-service, embeddings, threshold eval, inference, speculative decoding) / **platform part** (gateway, K8s, Istio, RBAC, CI, Terraform). Each reviews the other's code.
- [ ] Decide who takes which part

---

## Step 0: Kick-off

- [x] Environment: Docker Desktop, minikube, kubectl, Istio 1.31.1 (demo profile), Docker Hub `ethica79`
- [x] Subject chosen + proposal written (v3)
- [x] Proposal validated by the teacher (Dec 2026); he asked for an extra **event-driven service** (his example: order service → Redis list → delivery service keeping a partial replica)
- [ ] Choose support domain + dataset (Banking77 = banking, Bitext = e-commerce)
- [ ] Choose demo language (datasets are in English → English demo is simplest; French = translate part of the dataset)
- [x] Shared GitHub repo created: https://github.com/ZinebMEFTAH/TokenWise (branch `main`)
- [x] Both members can push to it (both pushed in Nov–Dec)
- [x] One Docker Hub namespace for the project: **`zineb36`** (Zineb owns the repo, so she sets the CI variable + secret; `ethica79/inference-service:1.0` was only the first manual push)
- [x] Zineb added `DOCKERHUB_USERNAME` + `DOCKERHUB_TOKEN` in the repo settings (both as secrets; the CI accepts it)
- [x] K8s manifests switched to `zineb36/tokenwise-*` images built by the CI
- [x] Project layout in `Project/`: `inference-service/`, `k8s/`, `models/` (git-ignored), README, .gitignore
- [ ] Rest of layout as services arrive: `gateway/`, `cache-service/`, `docker-compose.yml`, `.github/workflows/` (repo root)

## Weeks 1–2: inference-service on Kubernetes (→ 10/20)

- [x] llama.cpp server running locally with Qwen2.5-1.5B Q4 (check RAM usage): ~1.8 GB RAM with 4k context, ~46 tokens/s generation, 1–2 s per support answer (Docker image `ghcr.io/ggml-org/llama.cpp:server`, 1.16 GB)
- [x] `inference-service` FastAPI adapter: one OpenAI-compatible client (httpx), backend URL/model/key from env; `POST /generate`, `/health`, `/ready`, 502/504 on backend errors (ConfigMap/Secret wiring comes with the K8s step)
- [ ] Both modes work: local llama.cpp and external API
- [x] Dockerfile for the adapter (python:3.12-slim, non-root `appuser`, port 8080, .dockerignore); image `ethica79/inference-service:1.0` (217 MB) built and tested on a Docker network with llama-server (model stays mounted, not in the image)
- [x] Image pushed to Docker Hub: `ethica79/inference-service:1.0` (public)
- [x] Deployments + Services (port 80 → 8080) on minikube, namespace `tokenwise`: `inference-service` (2 replicas, liveness `/health`, readiness `/ready`, ConfigMap + optional Secret) and `llama-server` (PVC + init container that downloads the model once). Tested: self-healing, model reused from PVC after pod deletion
- [ ] Screenshots for the report (`kubectl get pods`, a `/generate` answer, a deleted pod coming back)

## Weeks 3–4: gateway + cache-service + database (→ 14/20, 16/20)

- [x] `gateway` (FastAPI, Zineb 02/12): `POST /answer` with `X-API-Key`, cache lookup then inference, stores new answers in the cache; Swagger on `/docs`
- [x] `cache-service` (FastAPI, Zineb 01/12): embeddings + pgvector cosine search (`/cache/lookup`), store answers (`/cache`). Uses sentence-transformers `all-MiniLM-L6-v2` (English-only, torch) instead of a multilingual fastembed model
- [x] cache-service: multilingual model `paraphrase-multilingual-MiniLM-L12-v2` with fastembed (ONNX, no PyTorch), same 384 dims; threshold 0.80 checked on 16 pairs (6/8 paraphrases hit, French ↔ English included, 0/8 wrong) — see cache-service/README
- [x] PostgreSQL + pgvector tables (Zineb): `teams` (hashed API key, daily quota, reserved tokens), `cache_entries` (question, answer, vector 384), `usage_logs`
- [x] `cache_entries.validated` (in the SQL + added by the cache-service at start-up on existing databases)
- [x] Cache warm-up: `k8s/warm-cache.sh` loads the 20 answers of `faq/faq.json`, already validated. A similar generated answer still waiting for the admin is never approved by the script
- [ ] `docker-compose.yml` for local dev (all services + db)
- [x] K8s: Deployment + Service for gateway and cache-service; PostgreSQL StatefulSet + volumeClaimTemplate + Secret + init-SQL ConfigMap (Zineb)
- [x] Reproducible database setup: `k8s/deploy.sh` creates `postgres-secret` (random password, never in Git) and the `postgres-init` ConfigMap from `database/*.sql`; `k8s/create-team.sh` creates a team + API key (hash only stored). Tested on Therence's minikube: 3 tables + pgvector created, key accepted by the gateway's hash, SQL-injection-safe
- [x] Images on Docker Hub instead of local-only `imagePullPolicy: Never`: manifests point to `zineb36/tokenwise-<service>:latest`, published by the CI
- [x] Probes + resources on gateway and cache-service
- [x] Probes + resources on postgres
- [x] Gateway ↔ cache ↔ inference works end to end in minikube (Zineb, 02/12: miss → generated + credits charged, same question → cache hit, 0 credits; usage rows checked) (**second service linked = 14/20**, **database = 16/20**)
- [x] Full stack re-run on Therence's minikube from the repo only (`deploy.sh`, images from Docker Hub, 04/12): new question MISS 4.0 s / 112 credits; same question HIT 0.13 s / 0 credits; English paraphrase HIT (similarity 0.83); same question in French MISS (English-only embeddings); wrong key 401; team with 100 credits 402; usage_logs match, no reservation left over

## Weeks 5–6: Istio, quotas, CI (→ 12/20 gateway requirement + extras)

- [x] Istio sidecar injection in namespace `tokenwise` (label in `namespace.yaml`): every pod 2/2 with `istio-proxy`, postgres excluded; app still works through the mesh (14/12)
- [x] Istio `Gateway` (`microservice-gateway`) + `VirtualService` exposing only the gateway (`/tokenwise/`), timeout 60 s, retries only on connection failures (no double billing) → **12/20**. Tested via `port-forward deployment/istio-ingressgateway 31380:8080`: answer MISS then HIT, 401 on bad key, internal services 404 from outside
- [x] Deleted the old Java ticketing resources in `default` (event-service, `ticketing-gateway`): `istioctl analyze` → no issues
- [x] Prometheus + Kiali installed (Istio addons), graph of `tokenwise` shows ingress → gateway → cache / inference → llama, and postgres over TCP
- [x] Swagger behind the prefix: `/tokenwise/docs` works, with `UVICORN_ROOT_PATH` in `gateway.yaml`
- [ ] Kiali graph screenshot of the mesh (Therence: port-forward svc/kiali 20001, namespace tokenwise, Display → Security)
- [x] API keys per team + daily token quota with reservation before generation and settlement on real tokens; 402 when credits are insufficient (Zineb)
- [x] Usage log: team, cache hit/miss, tokens, credits, latency (Zineb)
- [x] Answer validation: generated answers stored as pending (no duplicate while pending), only validated ones served; admin `GET /admin/pending`, `POST /admin/answers/{id}/approve`, `DELETE /admin/answers/{id}` (through the gateway); "Réponses à valider" section in the admin console. Tested: same question before validation → miss; after approval the English version hits (0.83)
- [x] inference-service unit tests: 7 pytest tests with a fake backend (httpx.MockTransport)
- [x] CI green on GitHub for the 3 services (04/12, commit `c785ac7`): images `zineb36/tokenwise-<service>:sha-<commit>` + `latest` on Docker Hub (compressed: inference 53 MB, gateway 64 MB, cache-service 460 MB)
- [x] Trivy scan in the CI, before the image is published: fails on a critical flaw that has a fix
- [x] CI workflows for the 3 services: one reusable workflow `_service.yml` (tests if a `tests/` folder exists → build → push on main, build-only on pull requests) + `inference-service.yml`, `gateway.yml`, `cache-service.yml` triggered by changes in their folder
- [x] Unit tests: gateway 11 (admin key, /me, admin endpoints refuse a team key, events never raise, cache hit free and published, no credits → model never called), cache-service 7 (threshold, lookup only validated, no duplicate pending)
- [x] gateway: returns a clean 503 when PostgreSQL is down (was a raw 500), with a test
- [x] CI builds the images for Intel and ARM (`linux/amd64,linux/arm64`): before that they could not start on a Mac with an Apple chip
- [x] cache-service: embedding model downloaded at build time, `HF_HUB_OFFLINE=1` at run time
- [x] cache-service + gateway: `PYTHONUNBUFFERED=1` / logging, messages visible in `kubectl logs`
- [x] Pinned versions in gateway/cache-service requirements.txt; cache-service image non-root; `.DS_Store` and the old proposal PDF duplicate removed

## Weeks 7–8: Security + resilience (→ 18/20)

- [x] `PeerAuthentication` mTLS STRICT: a pod outside the mesh can no longer reach any service (connection reset)
- [ ] Kiali screenshot with the mTLS padlocks (Display → Security)
- [x] `AuthorizationPolicy` per service, by ServiceAccount identity: ingress → gateway → cache / inference → llama only; everything else 403 (`k8s/security-check.sh`: 9/9 checks OK)
- [ ] Screenshot of `security-check.sh` output for the report
- [x] HTTPS on the Istio entry point: self-signed certificate created by `k8s/https-cert.sh` (Secret `tokenwise-tls`), port 443. Tested: console and admin login over TLS 1.3. HTTP is still open on port 80
- [x] RBAC part 1: one ServiceAccount per service, `automountServiceAccountToken: false` (no Kubernetes API access from the pods)
- [x] RBAC part 2: read-only `developer` Role + RoleBinding (`k8s/rbac.yaml`): can see pods/logs/deployments/Istio config; cannot delete, patch, read Secrets, exec, or leave the namespace. `k8s/rbac-check.sh`: 12/12 `kubectl auth can-i` checks + real Forbidden errors
- [ ] Screenshot of `rbac-check.sh` output for the report
- [x] NetworkPolicies (`k8s/networkpolicies.yaml`): PostgreSQL only from gateway, cache-service, usage-service; Redis only from gateway, usage-service. Enforced by minikube's kindnet (no Calico needed). `networkpolicy-check.sh`: intruder pod blocked, gateway open; proof: without the policies the intruder gets through
- [ ] Secrets only in K8s Secrets; non-root slim images
- [x] `DestinationRule` circuit breaker (outlierDetection) in front of inference-service. Same rule tested on 2 small pods, one always failing: 28 errors out of 60 requests without it, 3 with it
- [ ] API mode: Istio outbound `REGISTRY_ONLY` + `ServiceEntry` for the API provider only

## Event-driven service (asked by the teacher)

- [x] Service chosen: `usage-service` (per-team usage), with a Redis **list** as on the teacher's board (LPUSH / BRPOP; known limit: an event popped by a consumer that crashes mid-processing is lost; Redis Streams + ack would fix it, not done on purpose)
- [x] Redis in K8s (`k8s/redis.yaml`): Deployment + PVC (appendonly) + Service `tcp-redis`, own ServiceAccount, in the mesh; AuthorizationPolicy: only `gateway` and `usage-service`. Tested: LPUSH/BRPOP order, 2 waiting events survive a pod restart, usage-service identity → PONG, others → connection closed
- [x] Gateway publishes `question.answered` (team, cache hit/miss, tokens, credits, latency, time) with LPUSH after each answer, **in addition to** `usage_logs` (billing reads it). Publishing never fails an answer nor triggers the credit release (all errors caught and logged). Tested in the cluster: 3 answers → 3 valid events; Redis stopped → answer still 200, warning logged; Redis back → waiting events kept
- [x] `usage-service`: background thread BRPOPs events → own table `team_daily_usage` (created by the service, upsert per team/day); invalid events set aside in `tokenwise:events:invalid`; event put back if the DB is down; `GET /teams/{id}/usage`, `/queue`, `/health`, `/ready`; 13 unit tests. Tested locally against the cluster's Redis + Postgres: 5 events → exact counters, 4 events pushed while stopped → all counted after restart
- [ ] Demo: stop the consumer, events wait in the Redis list, restart it, it catches up
- [x] usage-service: Dockerfile (non-root, unbuffered logs), CI workflow (green), `k8s/usage-service.yaml`, AuthorizationPolicy (only the gateway: intruder → 403), in deploy.sh. Deployed: the 3 events waiting since step 3 were consumed, counters exact
- [ ] Screenshots for the event-driven part: `k8s/events-demo.sh` (tested: 5 events wait while the usage-service is stopped, all counted after restart)

## Frontend (presentation)

Decided 14/12: plain HTML + JavaScript served by nginx, behind the Istio entry point. Login = the team's API key (kept in the browser for the tab only); a separate admin key gives a read-only view of every team.

- [x] Admin key: random, generated by deploy.sh into Secret `admin-secret`, compared in constant time (`hmac.compare_digest`); `k8s/admin-key.sh` prints it (the read-only developer role cannot read Secrets, so cannot get it)
- [x] Gateway: `GET /me` (team or admin), `GET /usage` (own team only, from the usage-service), `GET /admin/usage` (admin only: team names/quotas from the DB + counters from the usage-service); usage-service `GET /usage` (all teams). Tested through Istio: team sees only itself, team key on admin endpoint → 403, admin sees every team
- [x] Frontend page (`frontend/`: index.html, app.js, style.css, no framework): login with the API key (sessionStorage, logout), team view (support chat with "Cache / Modèle" badge: time, credits, similarity; own 7-day usage refreshed after each answer), admin view (totals + table of every team, period 1/7/30 days). Answers rendered with textContent (model output never injected as HTML). Tested in a browser against the cluster: model 1,9 s / 91 credits then cache 0,08 s / 0 credit; admin sees 12 teams
- [x] Frontend in Kubernetes: nginx-unprivileged image (non-root, 8080), `k8s/frontend.yaml`, VirtualService route `/` (after `/tokenwise/`), AuthorizationPolicy (ingress only), in deploy.sh; shared CI gets `python: false` (no test job). Console opens at http://localhost:31380; security-check now 10/10 (intruder → frontend 403)
- [x] Frontend CI green (test job skipped) and deployment on `zineb36/tokenwise-frontend:latest`; every deployment now runs the CI images
- [ ] Demo in the browser + screenshots

## End: bonuses (→ 20/20 and extra points)

- [x] **gRPC** gateway → cache-service (`Lookup`, `Store`), contract in `proto/cache.proto`, REST kept for the admin endpoints. Median lookup: 31 ms with gRPC, 36 ms with REST
- [ ] **Similarity threshold** chosen on the support dataset (Banking77 / Bitext intents): cache hit correct if same intent → precision / hit-rate curve vs threshold
- [ ] **Speculative decoding** (local mode only): llama.cpp `--model-draft` with 0.5B; tokens/s, acceptance rate, effect of k
- [ ] Observability: Kiali, Prometheus + Grafana (cache hit rate, latency, per team), Jaeger trace
- [ ] HorizontalPodAutoscaler on inference-service
- [ ] ~~**Cloud**: GKE + Terraform~~ dropped 18/12 (no Google Cloud account); the manifests are cloud-ready (PVCs become persistent disks), to be said in the report
- [ ] *(optional)* Kafka/Redpanda events + nightly stats CronJob

## Demo + report

- [x] Minimal frontend: support chat + admin page (hit rate, credits per team, pending answers)
- [ ] Locust load test (~1000 questions drawn from the support dataset, several teams, paraphrases of the same intents)
- [ ] Measured: cost avoided in € (API mode), % served by cache, latency cached vs generated, per-team usage, over-quota refusal
- [ ] Resilience demo: delete an inference pod during the test, count failed requests
- [ ] Security screenshots: Kiali mTLS, 403 from AuthorizationPolicy, RBAC refusal, Trivy report
- [ ] Individual Google Labs screenshots (both members)
- [ ] Mini report written, email sent with repo link

---

## Log

| Date | Progress |
|---|---|
| 2026-10-14 | First attempt (Java/Spring "ticketing"): steps 1–4 done, then abandoned. |
| 2026-10-15 | Restart: new binôme, Python + FastAPI. |
| 2026-11-12 | Subject chosen: **TokenWise** (proposal v2 with Zineb Meftah). Roadmap rebuilt from the proposal. Next: validate proposal, create repo, start inference-service. |
| 2026-11-12 | Deadline confirmed: **31/01/2027**. |
| 2026-11-12 | Proposal v2 PDF reviewed and rebuilt (Istio instead of Linkerd, prof's K8s conventions, gRPC, PAWS-X threshold). LaTeX source deleted on request: the PDF can no longer be recompiled. Next: send proposal to teacher, create shared repo. |
| 2026-11-24 | Feasibility review (overall 7/10: strong fit with grading and AI CV, weak point = time with 68 days left and other projects). Use case decided: **customer support platform**. Threshold eval moved from PAWS-X to an intent-labelled support dataset (Banking77 / Bitext); added cache warm-up from FAQ, answer validation before caching, minimal chat + admin frontend. Next: pick domain/dataset + language with Zineb, send proposal, create repo. |
| 2026-11-24 | Proposal updated to **v3** (`proposition_projet.pdf`): customer-support use case, cache warm-up, validated answers, minimal frontend, threshold on Banking77 / Bitext instead of PAWS-X, GitHub link. Shared repo exists: github.com/ZinebMEFTAH/TokenWise. Next: check both can push, pick dataset + language, send proposal. |
| 2026-11-24 | Proposal v3: added Therence Thai as second member. Discussed replacing local llama.cpp with an external API (open question, see proposal: pluggable OpenAI-compatible backend recommended). |
| 2026-11-24 | Decided: **pluggable model backend** (inference-service = FastAPI adapter, local llama.cpp or external OpenAI-compatible API via ConfigMap/Secret; Istio ServiceEntry + REGISTRY_ONLY for egress). Proposal updated to **v4**. |
| 2026-11-24 | Step 1 started. Repo cloned locally. Step 1a: `Project/` layout + README + .gitignore (models excluded), not committed yet. Next 1b: run llama.cpp + Qwen2.5-1.5B locally, measure RAM / tokens/s. |
| 2026-11-24 | Step 1a committed (`9119ef8`, not pushed). Step 1b done: model `qwen2.5-1.5b-instruct-q4_k_m.gguf` (1.1 GB) in `Project/models/`, llama.cpp server container `llama-server` on :8080, OpenAI-compatible `/v1/chat/completions` works; 1.8 GB RAM, ~46 tok/s, 0.8–2 s per answer → local mode is viable. Next 1c: FastAPI adapter `inference-service`. |
| 2026-11-24 | Step 1c done: `Project/inference-service/` (main.py, requirements.txt, README). Tested against local llama-server: generate OK (~0.6 s), 422 on empty question, 503 /ready + 502 /generate when backend stopped, Swagger on /docs. Committed `df5894a` (layout `9119ef8` already pushed). API mode not tested (no key). Next 1d: Dockerfile + push to Docker Hub. |
| 2026-11-24 | Step 1d: Dockerfile + .dockerignore, image `ethica79/inference-service:1.0` built and tested (adapter + llama-server on Docker network `tokenwise`, called by name; /ready 503 with default localhost shows liveness vs readiness). Not committed, not pushed yet. Idea: move GitHub Actions (build + push to Docker Hub) right after step 1e so both members get images automatically. Next: user pushes image, then 1e minikube. |
| 2026-11-24 | Image `ethica79/inference-service:1.0` pushed to Docker Hub (public). Roadmap moved into the repo (`Project/ROADMAP.md`) so both members can see and edit it; proposal PDF in `Project/docs/`. Next: 1e minikube. |
| 2026-11-24 | Step 1e done: `k8s/` (namespace, llama-server, inference-service + README). Readiness kept inference pods out of traffic while llama.cpp started (no restarts). Found CPU throttling: llama.cpp started 20 threads under a 4-CPU limit → 10–12 s per answer; `-t 4` → 1.6–2 s. Self-healing and PVC reuse checked. **10/20 level reached.** Next: screenshots, then GitHub Actions (build + push images), then gateway + cache-service. |
| 2026-11-24 | CI started (moved earlier than planned): 7 unit tests for inference-service (fake backend), workflow `.github/workflows/inference-service.yml` (tests on every push/PR, build + push to Docker Hub on main, tag = commit id). Not active yet: Docker Hub variable/secret must be added in the repo settings (only the owner, Zineb, can do it on a personal repo). |
| 2026-11-24 | Decided: CI pushes to Zineb's Docker Hub (`zineb36`), she adds the token in the repo settings (option A, no credential sharing). CI commit held locally until the secret exists. |
| 2026-12-03 | Zineb pushed (01–02/12): cache-service, PostgreSQL + pgvector (3 tables), gateway with API keys, credits (reserve then settle) and usage logs, K8s manifests; end-to-end tested on her machine. Reviewed by Therence: flow and billing logic good; to fix: images local-only (`imagePullPolicy: Never`), Secret + init ConfigMap missing from repo, English-only embedding model, no answer validation, no probes/tests, unpinned deps. Therence's CI commits rebased on top (not pushed yet). Next: agree who does CI (both planned it), fix reproducibility, extend CI to 3 services. |
| 2026-12-03 | CI pushed (`afb07bf`). First GitHub Actions run: tests ✅ (7/7 on GitHub), build-and-push ❌ at `docker login` ("Username required") → Docker Hub variable + secret not set yet in the repo settings. Waiting for Zineb, then Re-run. |
| 2026-12-03 | CI extended to gateway + cache-service: reusable `_service.yml` + one caller per service; image names `tokenwise-<service>` (matches Zineb's local tags). Gateway/cache have no tests yet (CI warns). Dockerfiles of gateway/cache not built locally (Docker Desktop was off) → first CI run will tell. |
| 2026-12-03 | Local check before pushing the CI: gateway image builds (12 s, 268 MB, non-root, /health OK); cache-service builds (99 s, **2.12 GB** because of PyTorch, runs as root, /health + /embed OK, downloads its model from HF at startup). Gateway without DB → raw 500. |
| 2026-12-03 | CI for the 3 services pushed (`bbc7e88`): 3 runs, tests ✅ everywhere, build-and-push ❌ at `docker login` as expected (Docker Hub token not set yet). Next: Zineb adds variable + secret, then Re-run; meanwhile make the deployment reproducible. |
| 2026-12-04 | Reproducibility: `k8s/deploy.sh` (namespace, DB Secret, init ConfigMap from `database/`, all manifests in order) + `k8s/create-team.sh`; manifests switched to `zineb36/tokenwise-*:latest`; k8s README rewritten for the whole stack. DB part tested on minikube. Not pushed yet: images don't exist on Docker Hub until someone re-runs the CI. Next: re-run CI → full stack test from the repo. |
| 2026-12-04 | CI fixed: `DOCKERHUB_USERNAME` was stored as a secret while the workflow read a variable ("Username required"); workflow now accepts both (`c785ac7`). **CI green for the 3 services**, images on Docker Hub. Next: push deploy.sh commit, full-stack test on minikube from the repo. |
| 2026-12-04 | **Full end-to-end test from the repo** on Therence's minikube: 6 pods from Docker Hub images, cache hit ~30× faster than generation (0.1 s vs 2–5 s) and free; paraphrase in English hits at 0.83 (threshold 0.80, close!), French version of the same question misses → confirms the need for a multilingual embedding model. Next: multilingual embeddings + threshold eval, answer validation, probes, then Istio. |
| 2026-12-14 | Status review: no commit since 04/12. Ticked 3 boxes already done (both push, Docker Hub secrets, manifests on Docker Hub images). 48 days left; must-have next: Istio (12/20 + 18/20), security, proposal to the teacher, screenshots/report. |
| 2026-12-14 | Istio step A: sidecar injection enabled for `tokenwise` (declarative, in `namespace.yaml`), postgres excluded by annotation (course convention). Pods 2/2 (native sidecars), all proxies synced with istiod 1.31.1, end-to-end request OK (miss then hit); gateway's Envoy log shows its outbound calls to cache-service and inference-service. Next: step B, Istio Gateway + VirtualService. |
| 2026-12-14 | Istio step B: `k8s/istio/gateway.yaml` (Gateway + VirtualService, only the gateway exposed under `/tokenwise/`), added to deploy.sh. Port names fixed (`http`, `tcp-postgres`) and postgres sidecar opt-out moved to a label after `istioctl analyze`. Request through the ingress: `server: istio-envoy`, MISS 1.1 s then HIT 43 ms; internal paths 404. **12/20 level reached.** Remaining analyzer error: conflict with the old `ticketing-gateway`. |
| 2026-12-14 | Old Java project removed from the cluster (analyze clean). Prometheus + Kiali installed; 54 requests sent through the ingress. Kiali graph: every HTTP edge between meshed services is already **100 % mTLS** (Istio auto-mTLS, PERMISSIVE mode); gateway/cache → postgres is plain TCP (0 %, no sidecar on the DB). Next: screenshot, then PeerAuthentication STRICT + AuthorizationPolicy (18/20). |
| 2026-12-14 | Security (Istio): one ServiceAccount per service (no API token mounted), PeerAuthentication STRICT, one AuthorizationPolicy per service. Before: every pod could call cache, inference, llama directly. After: outsider (no sidecar) → connection reset; intruder (mesh, no rights) → 403; gateway → llama (skipping a hop) → 403; legitimate path through the ingress still works (MISS then HIT). `k8s/security-check.sh` reproduces it (9/9 OK). Next: RBAC developer role, NetworkPolicy for postgres, screenshots. |
| 2026-12-14 | RBAC developer role: ServiceAccount `developer` + Role `developer-readonly` (get/list/watch only, no Secrets, no exec) + RoleBinding, added to deploy.sh. `rbac-check.sh` 12/12 as expected; real `delete deployment` and `get secret` as developer → Forbidden. Check scripts now exit non-zero only on an unexpected result. **18/20 security requirements covered** (mTLS, AuthorizationPolicy, RBAC); still open: NetworkPolicy for postgres (Calico). |
| 2026-12-14 | **Proposal validated by the teacher.** He asks for an extra event-driven service (board: order service pushes "order created / item added / address changed" events to a Redis list, delivery service pops them in a background task and keeps a partial replica: order number + address). Proposed mapping: gateway emits `question.answered` events → new `usage-service` keeps per-team usage. To decide with Zineb. |
| 2026-12-14 | Event service step 1: Redis deployed (list-based queue as on the board, appendonly + PVC, mesh + AuthorizationPolicy). Next step 2: `usage-service` (background BRPOP loop → per-team daily counters in its own table, `GET /teams/{id}/usage`). |
| 2026-12-14 | Event service step 2: `usage-service` written and tested (13 unit tests; run locally against the cluster: counters exact, invalid message set aside, events wait while the service is down and are caught up). Next: step 3, gateway publishes `question.answered` (Zineb's code: ask her or agree that we do it). |
| 2026-12-14 | Event service step 3: gateway publishes events (Zineb agreed to the change; ~60 lines in `gateway/main.py`, `redis` added to its requirements, `REDIS_HOST` in `gateway.yaml`). Tested with an image built inside minikube (`zineb36/tokenwise-gateway:test`, pull policy patched to IfNotPresent): after the push, set the deployment back to `:latest` + `imagePullPolicy: Always`. Next: step 4, usage-service Dockerfile + CI + K8s. |
| 2026-12-14 | Event service step 4: CI green for usage-service and the new gateway, both deployed from Docker Hub. Bug found: Kubernetes injects `REDIS_PORT=tcp://<ip>:6379` for the `redis` Service (legacy service links), which overrode our `REDIS_PORT` → crash loop. Fixed with `enableServiceLinks: false` + explicit `REDIS_PORT` in gateway and usage-service manifests. Commits no longer carry a Claude co-author line (user's request). Next: step 5 demo + screenshots. |
| 2026-12-14 | Frontend step 1 (server side): admin key Secret + `admin-key.sh`, gateway `/me`, `/usage`, `/admin/usage`, usage-service `/usage`. Tested in the cluster with images built in minikube (`:test`, pull policy patched): after the push, set gateway and usage-service back to `:latest` + `imagePullPolicy: Always`. Next: frontend page. |
| 2026-12-14 | Frontend step 2: page written and tested in the browser through a local dev proxy to the Istio entry point (team and admin views). Bug fixed: views' `display: grid` overrode the `hidden` attribute. CI green for the step-1 gateway/usage-service changes, deployments back on `:latest`. Next: step 3, nginx image + CI + K8s + Istio route `/`. |
| 2026-12-14 | Comment cleanup across the codebase (187 lines removed, no code change, tests green). End of day: commits `5dbc162` (frontend) and `f8fd709` (comments) not pushed yet. Next session: push, then frontend step 3 (nginx image + CI + K8s + Istio route `/`), clean up the test teams before the demo, NetworkPolicy for postgres, GKE, report. |
| 2026-12-18 | **Deadline moved to 04/01/2027.** Doing now: multilingual embeddings, answer validation, gateway/cache tests, test-team cleanup. |
| 2026-12-18 | Done: multilingual embeddings (fastembed, model in the image, threshold 0.80 measured), answer validation (pending → admin approves/rejects, console section), tests for gateway (11) and cache-service (7), probes/resources, pinned deps. Database cleaned: only `therence-demo` kept, cache emptied (old embeddings not comparable). Tested in the cluster with `:test` images; after the push, set gateway and cache-service back to `:latest` + Always. Next: push, frontend in K8s, NetworkPolicy, screenshots, report (deadline 04/01). |
| 2026-12-18 | Frontend deployed in the cluster behind Istio (`/` → console, `/tokenwise/` → gateway). Pitfalls: a `.dockerignore` listing `Dockerfile` broke `minikube image build`, which still exits 0 on failure. CI green for the multilingual cache + validation (gateway, cache-service back on `:latest`). Frontend still on its `:test` image until its CI runs. |
| 2026-12-18 | NetworkPolicies for PostgreSQL and Redis, tested (with vs without policy). Recent minikube's kindnet enforces them, so the cluster did not need to be recreated with Calico. **All 18/20 security items done** (Istio entry, mTLS STRICT, AuthorizationPolicy, RBAC, NetworkPolicy). Next: GKE (20/20), screenshots, report. |
| 2026-12-18 | Decision: no GKE (no cloud account), focus on screenshots and the report for 04/01. |
| 2026-12-18 | CI green for the 5 services, frontend on its CI image. `k8s/events-demo.sh` for the event-driven screenshot. Screenshot checklist in `docs/report/captures/README.md`. Next: Therence takes the screenshots, report written in LaTeX in `docs/report/`. |
| 2026-12-19 | Gateway: 503 when the database is down + test (12 tests). CI: images built for Intel and ARM, the 5 workflows are green. New version deployed on Zineb's minikube (Istio 1.31.1, 3 GB of memory): console, admin, cache, usage-service and database OK. The llama-server is stopped there because it does not fit in memory, so the screenshots with real answers have to be made on Therence's machine. Next: HTTPS on the Istio entry point. |
| 2026-12-19 | HTTPS added on the Istio entry point and tested on Zineb's minikube. Next: Trivy scan in the CI. |
| 2026-12-19 | Trivy added to the CI, the 5 images pass. First scan: 39 high/critical flaws with a fix (5 critical) in the frontend image, all from `nginx-unprivileged`, not updated since October. Switched to the official `nginx:stable-alpine`, still non-root on 8080: 0 critical left. Next: gRPC between gateway and cache-service. |
| 2026-12-19 | gRPC between the gateway and the cache-service, tested on Zineb's minikube: store, approve, then hit with another wording; another service calling the gRPC port gets `RBAC: access denied`. To update a cluster: `kubectl apply -f k8s/cache-service.yaml` (new port 50051), then restart cache-service and gateway together, the new gateway does not work with the old cache-service. Next: cache warm-up with a FAQ. |
| 2026-12-19 | Cache warm-up with a 20-question FAQ, tested on Zineb's minikube. With 20 reworded questions (10 English, 10 French) and the threshold at 0.80: 9 right answers from the cache, 11 misses, 0 wrong answer; 10 unrelated questions: 0 false hit (highest similarity 0.56). Next: choose the threshold on a bigger dataset, 0.80 looks too strict. |
| 2026-12-19 | inference-service back to ClusterIP, probes and limits on postgres, circuit breaker, Swagger on `/tokenwise/docs`. Tested on Zineb's minikube. |
| 2026-12-20 | First version of the mini report in `docs/report/` (LaTeX + PDF). Each screenshot appears in it once its PNG is in `captures/`. Still to do: the 13 screenshots, Therence's review. |
