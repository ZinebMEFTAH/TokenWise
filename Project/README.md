# TokenWise

A distributed gateway in front of an LLM for a customer-support platform: it recognises a question already asked in another form (semantic cache) and returns the validated answer without calling the model. Per-team API keys, quotas and usage accounting.

Binôme: Zineb Meftah, Therence Thai. M1 MLSD, Programmation distribuée (Benoît Charroux).

## Layout

| Folder | Content |
|---|---|
| `inference-service/` | FastAPI adapter in front of the model: local llama.cpp or external OpenAI-compatible API |
| `gateway/` | Entry point: team API keys, credits (reserve then settle on real tokens), cache then model, usage log |
| `cache-service/` | Semantic cache: embeddings + pgvector nearest-neighbour search |
| `frontend/` | Web console (HTML/JS, nginx): team chat with cache/model badges, own usage; admin view of every team and answers to validate |
| `usage-service/` | Event consumer: pops `question.answered` events from Redis, keeps per-team daily usage, `GET /teams/{id}/usage` |
| `proto/` | gRPC contract between the gateway and the cache-service |
| `faq/` | Support FAQ (20 questions and answers) used to fill the cache at the start |
| `database/` | PostgreSQL tables (`teams`, `cache_entries`, `usage_logs`), loaded on first start |
| `k8s/` | Kubernetes manifests + `deploy.sh` / `create-team.sh` ([how to deploy](k8s/README.md)) |
| `models/` | GGUF model files, downloaded locally, not committed |
| `docs/` | Project proposal and report (`report/rapport.pdf`) |

Progress and plan: [ROADMAP.md](ROADMAP.md) (tick boxes and add a log line when you finish something).
