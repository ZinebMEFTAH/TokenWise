# cache-service

Semantic cache: turns a question into a 384-number embedding (multilingual model `paraphrase-multilingual-MiniLM-L12-v2`, run with fastembed / ONNX, baked into the image) and finds the closest **validated** answer in PostgreSQL with pgvector.

| Method | Path | |
|---|---|---|
| POST | `/cache/lookup` | Closest validated answer; hit if similarity ≥ `CACHE_SIMILARITY_THRESHOLD` (0.80) |
| POST | `/cache` | Stores a generated answer as **pending** (not served until approved); no duplicate if a similar answer is already pending |
| GET | `/cache/pending` | Answers waiting for validation |
| POST | `/cache/{id}/approve` | Validates an answer: from now on it is served from the cache |
| DELETE | `/cache/{id}` | Rejects (deletes) an answer |

## gRPC

The gateway calls `Lookup` and `Store` through gRPC (port 50051) for every question. They do the same work as `/cache/lookup` and `/cache`. The contract is in [`proto/cache.proto`](../proto/cache.proto); after changing it, `proto/generate.sh` creates the Python code again in both services. The admin endpoints stay in REST.

Same lookup measured from the gateway pod through Istio (40 calls each, minikube on a Mac with 8 GB): REST 36 ms, gRPC 31 ms (median). The difference is small because most of the time goes into the embedding and the database search.

Only the gateway may call this service (Istio AuthorizationPolicy); the admin endpoints are reached through the gateway's `/admin/...` with the admin key.

## Choosing the threshold

16 hand-written support question pairs, 8 with the same intent (English paraphrases, English ↔ French, French paraphrases) and 8 with a different intent that look alike ("reset my password" / "change my email"):

| Threshold | Same intent served from the cache | Different intent wrongly served |
|---|---|---|
| 0.70 | 7 / 8 | 1 / 8 |
| 0.75 | 6 / 8 | 1 / 8 |
| **0.80** | **6 / 8** | **0 / 8** |
| 0.85 | 3 / 8 | 0 / 8 |
| 0.90 | 1 / 8 | 0 / 8 |

0.80 is the lowest threshold with no wrong answer. A cached answer is returned in the language it was written in, even when the new question is in another language.

## Tests

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/pytest -v
```
