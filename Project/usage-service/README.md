# usage-service

The consumer side of TokenWise's event-driven part, as in the course's example (an order service pushes events onto a Redis list, a delivery service pops them in a background task and keeps a partial copy of the data).

```
gateway ──LPUSH──► Redis list "tokenwise:events" ──BRPOP──► usage-service (background thread)
                                                              └─► table team_daily_usage (its own copy)
```

## Event

One JSON object per answered question, pushed by the gateway:

```json
{"type": "question.answered", "team_id": 3, "cache_hit": false,
 "prompt_tokens": 32, "completion_tokens": 80, "credits": 112,
 "latency_ms": 3978, "at": "2026-12-14T10:12:03Z"}
```

An invalid event never blocks the queue: it is moved to `tokenwise:events:invalid`. If the database is down, the event is put back at the head of the queue.

## API

| Method | Path | |
|---|---|---|
| GET | `/teams/{team_id}/usage?days=7` | Per-day counters + totals (questions, cache hits, hit rate, tokens, credits, average latency) |
| GET | `/queue` | Events waiting in Redis, and invalid ones |
| GET | `/health` | Liveness |
| GET | `/ready` | Redis and the database answer (503 otherwise) |

## Data

Table `team_daily_usage`, created by the service at start-up and written only by it: one row per team and day, incremented by each event (`INSERT … ON CONFLICT DO UPDATE`). Only counters are copied, never the questions or answers.

Known limit (lists, as in the course): an event popped by a consumer that crashes before writing it is lost. Redis Streams with a consumer group and acknowledgements would fix it.

| Variable | Default |
|---|---|
| `REDIS_HOST`, `REDIS_PORT` | `redis`, `6379` |
| `EVENT_QUEUE` | `tokenwise:events` |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | `postgres`, `5432`, from the `postgres-secret` Secret |

## Tests

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/pytest -v
```
