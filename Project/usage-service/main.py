"""usage-service: the consumer side of TokenWise's event-driven part.

The gateway LPUSHes one JSON event per answered question onto a Redis list.
A background thread here BRPOPs them and keeps this service's own partial copy of
the data: per-team, per-day counters in the team_daily_usage table, which only this
service writes. The REST API reads that copy.
"""
import json
import logging
import os
import threading
from contextlib import asynccontextmanager
from datetime import date, datetime

import psycopg
import redis
from fastapi import FastAPI, HTTPException, Query

REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
QUEUE = os.getenv("EVENT_QUEUE", "tokenwise:events")
INVALID_QUEUE = QUEUE + ":invalid"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("usage-service")


# --------------------------------------------------
# Events
# --------------------------------------------------

EVENT_TYPE = "question.answered"
NUMBER_FIELDS = ["team_id", "prompt_tokens", "completion_tokens", "credits", "latency_ms"]


class InvalidEvent(ValueError):
    pass


def parse_event(raw) -> dict:
    """Checks one event from the queue and returns the values to count."""
    try:
        event = json.loads(raw)
    except (TypeError, ValueError):
        raise InvalidEvent("not JSON")
    if not isinstance(event, dict) or event.get("type") != EVENT_TYPE:
        raise InvalidEvent("unknown event type")

    for field in NUMBER_FIELDS:
        value = event.get(field)
        # bool is a subclass of int in Python: refuse true/false where a number is expected
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise InvalidEvent(f"bad field {field}")
    if not isinstance(event.get("cache_hit"), bool):
        raise InvalidEvent("bad field cache_hit")
    try:
        day = datetime.fromisoformat(event["at"]).date()
    except (KeyError, TypeError, ValueError):
        raise InvalidEvent("bad field at")

    return {
        "team_id": event["team_id"],
        "day": day,
        "cache_hit": 1 if event["cache_hit"] else 0,
        "prompt_tokens": event["prompt_tokens"],
        "completion_tokens": event["completion_tokens"],
        "credits": event["credits"],
        "latency_ms": event["latency_ms"],
    }


# --------------------------------------------------
# This service's own table (the partial copy)
# --------------------------------------------------

CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS team_daily_usage (
    team_id           BIGINT NOT NULL,
    day               DATE   NOT NULL,
    questions         BIGINT NOT NULL DEFAULT 0,
    cache_hits        BIGINT NOT NULL DEFAULT 0,
    prompt_tokens     BIGINT NOT NULL DEFAULT 0,
    completion_tokens BIGINT NOT NULL DEFAULT 0,
    credits           BIGINT NOT NULL DEFAULT 0,
    total_latency_ms  BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (team_id, day)
)
"""

# Creates the team's row for that day, or adds the event to it
COUNT_EVENT = """
INSERT INTO team_daily_usage
    (team_id, day, questions, cache_hits, prompt_tokens, completion_tokens, credits, total_latency_ms)
VALUES
    (%(team_id)s, %(day)s, 1, %(cache_hit)s, %(prompt_tokens)s, %(completion_tokens)s, %(credits)s, %(latency_ms)s)
ON CONFLICT (team_id, day) DO UPDATE SET
    questions         = team_daily_usage.questions + 1,
    cache_hits        = team_daily_usage.cache_hits + EXCLUDED.cache_hits,
    prompt_tokens     = team_daily_usage.prompt_tokens + EXCLUDED.prompt_tokens,
    completion_tokens = team_daily_usage.completion_tokens + EXCLUDED.completion_tokens,
    credits           = team_daily_usage.credits + EXCLUDED.credits,
    total_latency_ms  = team_daily_usage.total_latency_ms + EXCLUDED.total_latency_ms
"""


def db_connect():
    return psycopg.connect(
        host=os.getenv("DB_HOST", "postgres"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        connect_timeout=5,
    )


def redis_client():
    return redis.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True, socket_timeout=10)


# --------------------------------------------------
# Background task: consume the events
# --------------------------------------------------

def consume(stop: threading.Event):
    queue = redis_client()
    conn = None
    while not stop.is_set():
        raw = None
        try:
            if conn is None:
                conn = db_connect()
                conn.execute(CREATE_TABLE)
                conn.commit()
                log.info("connected to the database, waiting for events on %s", QUEUE)

            # Wait up to 5 s for an event, so the thread notices a shutdown request
            item = queue.brpop(QUEUE, timeout=5)
            if item is None:
                continue
            raw = item[1]

            try:
                event = parse_event(raw)
            except InvalidEvent as error:
                # Never block the queue on a bad message: set it aside and go on
                log.warning("invalid event (%s), moved to %s", error, INVALID_QUEUE)
                queue.lpush(INVALID_QUEUE, raw)
                continue

            conn.execute(COUNT_EVENT, event)
            conn.commit()
            log.info("counted: team %s, %s, cache_hit=%s", event["team_id"], event["day"], bool(event["cache_hit"]))

        except psycopg.Error as error:
            log.error("database error: %s; retrying in 2 s", error)
            if raw is not None:
                # Put the event back where it was (BRPOP takes from the right end)
                try:
                    queue.rpush(QUEUE, raw)
                except redis.RedisError:
                    log.error("could not put the event back, it is lost")
            if conn is not None:
                conn.close()
            conn = None
            stop.wait(2)
        except redis.RedisError as error:
            log.error("redis error: %s; retrying in 2 s", error)
            stop.wait(2)

    if conn is not None:
        conn.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    stop = threading.Event()
    worker = threading.Thread(target=consume, args=(stop,), name="consumer", daemon=True)
    worker.start()
    yield
    stop.set()
    worker.join(timeout=10)


app = FastAPI(title="TokenWise usage-service", lifespan=lifespan)


# --------------------------------------------------
# API
# --------------------------------------------------

def summarize(team_id: int, rows: list) -> dict:
    """Builds the API answer from the team's rows (day, questions, cache_hits, ...)."""
    days = [
        {
            "day": day.isoformat(),
            "questions": questions,
            "cache_hits": cache_hits,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "credits": credits,
            "avg_latency_ms": round(total_latency / questions) if questions else 0,
        }
        for day, questions, cache_hits, prompt_tokens, completion_tokens, credits, total_latency in rows
    ]
    questions = sum(d["questions"] for d in days)
    cache_hits = sum(d["cache_hits"] for d in days)
    return {
        "team_id": team_id,
        "days": days,
        "total": {
            "questions": questions,
            "cache_hits": cache_hits,
            "cache_hit_rate": round(cache_hits / questions, 3) if questions else 0.0,
            "tokens": sum(d["prompt_tokens"] + d["completion_tokens"] for d in days),
            "credits": sum(d["credits"] for d in days),
        },
    }


def summarize_teams(rows: list) -> list:
    """One line per team (team_id, questions, cache_hits, tokens, credits, total_latency_ms)."""
    return [
        {
            "team_id": team_id,
            "questions": questions,
            "cache_hits": cache_hits,
            "cache_hit_rate": round(cache_hits / questions, 3) if questions else 0.0,
            "tokens": tokens,
            "credits": credits,
            "avg_latency_ms": round(total_latency / questions) if questions else 0,
        }
        for team_id, questions, cache_hits, tokens, credits, total_latency in rows
    ]


@app.get("/health")
def health():
    # Liveness: the process is up
    return {"status": "ok"}


@app.get("/ready")
def ready():
    # Readiness: Redis and the database answer
    try:
        redis_client().ping()
        with db_connect() as conn:
            conn.execute("SELECT 1")
    except (redis.RedisError, psycopg.Error):
        raise HTTPException(status_code=503, detail="Redis or database not reachable")
    return {"status": "ready"}


@app.get("/queue")
def queue_status():
    # How many events wait to be counted (useful to watch the consumer catch up)
    try:
        queue = redis_client()
        return {"waiting": queue.llen(QUEUE), "invalid": queue.llen(INVALID_QUEUE)}
    except redis.RedisError:
        raise HTTPException(status_code=503, detail="Redis not reachable")


@app.get("/teams/{team_id}/usage")
def team_usage(team_id: int, days: int = Query(default=7, ge=1, le=90)):
    try:
        with db_connect() as conn:
            rows = conn.execute(
                """
                SELECT day, questions, cache_hits, prompt_tokens, completion_tokens, credits, total_latency_ms
                FROM team_daily_usage
                WHERE team_id = %s AND day > CURRENT_DATE - %s::int
                ORDER BY day
                """,
                (team_id, days),
            ).fetchall()
    except psycopg.Error:
        raise HTTPException(status_code=503, detail="Database not reachable")
    return summarize(team_id, rows)


@app.get("/usage")
def all_teams_usage(days: int = Query(default=7, ge=1, le=90)):
    # Totals for every team (read by the gateway's admin view)
    try:
        with db_connect() as conn:
            rows = conn.execute(
                """
                SELECT team_id, SUM(questions)::bigint, SUM(cache_hits)::bigint,
                       SUM(prompt_tokens + completion_tokens)::bigint, SUM(credits)::bigint,
                       SUM(total_latency_ms)::bigint
                FROM team_daily_usage
                WHERE day > CURRENT_DATE - %s::int
                GROUP BY team_id
                ORDER BY team_id
                """,
                (days,),
            ).fetchall()
    except psycopg.Error:
        raise HTTPException(status_code=503, detail="Database not reachable")
    return {"days": days, "teams": summarize_teams(rows)}
