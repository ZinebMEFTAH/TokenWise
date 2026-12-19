import os
import time
import hashlib
import hmac
import json
import logging
import math
from datetime import datetime, timezone

import grpc
import httpx
import psycopg
import redis

import cache_pb2
import cache_pb2_grpc

from fastapi import FastAPI, HTTPException, Header, Query
from pydantic import BaseModel, Field


CACHE_SERVICE_URL = os.getenv(
    "CACHE_SERVICE_URL",
    "http://cache-service"
)

# Lookup and store go through gRPC, the admin endpoints still use REST
CACHE_GRPC_URL = os.getenv(
    "CACHE_GRPC_URL",
    "cache-service:50051"
)

cache_stub = cache_pb2_grpc.CacheStub(
    grpc.insecure_channel(CACHE_GRPC_URL)
)

INFERENCE_SERVICE_URL = os.getenv(
    "INFERENCE_SERVICE_URL",
    "http://inference-service"
)

MAX_COMPLETION_TOKENS = 512

SYSTEM_PROMPT = os.getenv(
    "SYSTEM_PROMPT",
    "You are a customer support assistant. Answer briefly and politely."
)

# One event per answered question for the usage-service, pushed onto a Redis list
REDIS_HOST = os.getenv("REDIS_HOST", "redis")

REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))

EVENT_QUEUE = os.getenv("EVENT_QUEUE", "tokenwise:events")

events = redis.Redis(
    host=REDIS_HOST,
    port=REDIS_PORT,
    socket_timeout=2,
    socket_connect_timeout=2
)

log = logging.getLogger("gateway")

USAGE_SERVICE_URL = os.getenv(
    "USAGE_SERVICE_URL",
    "http://usage-service"
)

# Comes from the admin-secret Secret. If it is empty, nobody is admin.
ADMIN_API_KEY = os.getenv("ADMIN_API_KEY", "")


app = FastAPI(
    title="TokenWise Gateway",
    description="API Gateway for TokenWise",
    version="1.0.0"
)


class AnswerRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


def get_db_connection():

    try:

        return psycopg.connect(
            host=os.getenv("DB_HOST"),
            port=os.getenv("DB_PORT", "5432"),
            dbname=os.getenv("DB_NAME"),
            user=os.getenv("DB_USER"),
            password=os.getenv("DB_PASSWORD"),
            connect_timeout=5
        )

    except psycopg.OperationalError:

        raise HTTPException(
            status_code=503,
            detail="Database is unavailable"
        )


def authenticate_team(api_key: str):

    api_key_hash = hashlib.sha256(
        api_key.encode()
    ).hexdigest()

    with get_db_connection() as conn:

        with conn.cursor() as cursor:

            cursor.execute(
                """
                SELECT id, name, daily_token_quota
                FROM teams
                WHERE api_key_hash = %s
                """,
                (api_key_hash,)
            )

            team = cursor.fetchone()

    if team is None:

        raise HTTPException(
            status_code=401,
            detail="Invalid API key"
        )

    return {
        "id": team[0],
        "name": team[1],
        "daily_token_quota": team[2]
    }


def estimate_prompt_tokens(question: str):

    # Over-estimate on purpose: about one token per character, system prompt included
    return len(SYSTEM_PROMPT) + len(question)


def reserve_credits(team_id: int, amount: int):

    with get_db_connection() as conn:

        with conn.cursor() as cursor:

            cursor.execute(
                """
                UPDATE teams
                SET reserved_tokens = reserved_tokens + %s
                WHERE id = %s

                AND daily_token_quota
                    - reserved_tokens
                    - (
                        SELECT COALESCE(SUM(credits_charged), 0)
                        FROM usage_logs
                        WHERE team_id = teams.id
                        AND created_at >= (
                            date_trunc('day', NOW() AT TIME ZONE 'UTC')
                            AT TIME ZONE 'UTC'
                        )
                        AND created_at < (
                            (date_trunc('day', NOW() AT TIME ZONE 'UTC') + INTERVAL '1 day')
                            AT TIME ZONE 'UTC'
                        )
                    ) >= %s

                RETURNING reserved_tokens
                """,
                (amount, team_id, amount)
            )

            result = cursor.fetchone()

    return result is not None


def release_credits(team_id: int, amount: int):

    with get_db_connection() as conn:

        with conn.cursor() as cursor:

            cursor.execute(
                """
                UPDATE teams
                SET reserved_tokens = GREATEST(
                    reserved_tokens - %s,
                    0
                )
                WHERE id = %s
                """,
                (amount, team_id)
            )


def record_usage(
    team_id: int,
    cache_entry_id,
    cache_hit: bool,
    prompt_tokens: int,
    completion_tokens: int,
    latency_ms: int,
    reserved_amount: int = 0
):

    credits_charged = (
        prompt_tokens + completion_tokens
        if not cache_hit
        else 0
    )

    with get_db_connection() as conn:

        with conn.cursor() as cursor:

            if reserved_amount > 0:

                cursor.execute(
                    """
                    UPDATE teams
                    SET reserved_tokens = GREATEST(
                        reserved_tokens - %s,
                        0
                    )
                    WHERE id = %s
                    """,
                    (reserved_amount, team_id)
                )

            cursor.execute(
                """
                INSERT INTO usage_logs (
                    team_id,
                    cache_entry_id,
                    cache_hit,
                    prompt_tokens,
                    completion_tokens,
                    credits_charged,
                    latency_ms
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    team_id,
                    cache_entry_id,
                    cache_hit,
                    prompt_tokens,
                    completion_tokens,
                    credits_charged,
                    latency_ms
                )
            )

    return credits_charged


def publish_event(
    team_id: int,
    cache_hit: bool,
    prompt_tokens: int,
    completion_tokens: int,
    credits: int,
    latency_ms: int
):

    event = {
        "type": "question.answered",
        "team_id": team_id,
        "cache_hit": cache_hit,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "credits": credits,
        "latency_ms": latency_ms,
        "at": datetime.now(timezone.utc).isoformat()
    }

    try:

        events.lpush(EVENT_QUEUE, json.dumps(event))

    except Exception as error:

        # If Redis is down we only log it. The user still gets the answer, and an
        # exception here would also end up in the credit release below.
        log.warning("Usage event not published: %s", error)


@app.get("/health")
def health():

    return {"status": "ok"}


@app.get("/db-health")
def db_health():

    try:

        with get_db_connection() as conn:

            with conn.cursor() as cursor:

                cursor.execute("SELECT 1")
                cursor.fetchone()

        return {"database": "connected"}

    except Exception:

        raise HTTPException(
            status_code=503,
            detail="Database connection failed"
        )


@app.get("/protected")
def protected(x_api_key: str = Header(...)):

    team = authenticate_team(x_api_key)

    return {
        "message": "Authentication successful",
        "team": team
    }


def is_admin(api_key: str):

    if not ADMIN_API_KEY:
        return False

    # compare_digest takes the same time whatever the input, so timing the
    # response does not tell how much of a guessed key was right
    return hmac.compare_digest(
        api_key.encode(),
        ADMIN_API_KEY.encode()
    )


def require_admin(api_key: str):

    if not is_admin(api_key):

        raise HTTPException(
            status_code=403,
            detail="Admin key required"
        )


def fetch_usage(path: str):

    try:

        response = httpx.get(
            f"{USAGE_SERVICE_URL}{path}",
            timeout=10.0
        )

        response.raise_for_status()

        return response.json()

    except httpx.HTTPError:

        raise HTTPException(
            status_code=502,
            detail="Usage service is unavailable"
        )


@app.get("/me")
def me(x_api_key: str = Header(...)):

    # The console calls this after login to pick the team page or the admin page

    if is_admin(x_api_key):
        return {"role": "admin"}

    team = authenticate_team(x_api_key)

    return {
        "role": "team",
        "team": {
            "name": team["name"],
            "daily_token_quota": team["daily_token_quota"]
        }
    }


@app.get("/usage")
def team_usage(
    x_api_key: str = Header(...),
    days: int = Query(default=7, ge=1, le=90)
):

    # a team can only see its own numbers

    team = authenticate_team(x_api_key)

    usage = fetch_usage(f"/teams/{team['id']}/usage?days={days}")

    usage["team_name"] = team["name"]

    return usage


@app.get("/admin/usage")
def admin_usage(
    x_api_key: str = Header(...),
    days: int = Query(default=7, ge=1, le=90)
):

    require_admin(x_api_key)

    # Names and quotas come from our teams table, the counters from the
    # usage-service (it only stores team ids)

    with get_db_connection() as conn:

        with conn.cursor() as cursor:

            cursor.execute(
                """
                SELECT id, name, daily_token_quota
                FROM teams
                ORDER BY name
                """
            )

            teams = cursor.fetchall()

    usage = {
        row["team_id"]: row
        for row in fetch_usage(f"/usage?days={days}")["teams"]
    }

    rows = []

    for team_id, name, quota in teams:

        counters = usage.get(team_id, {})

        rows.append({
            "team_id": team_id,
            "name": name,
            "daily_token_quota": quota,
            "questions": counters.get("questions", 0),
            "cache_hits": counters.get("cache_hits", 0),
            "cache_hit_rate": counters.get("cache_hit_rate", 0.0),
            "tokens": counters.get("tokens", 0),
            "credits": counters.get("credits", 0),
            "avg_latency_ms": counters.get("avg_latency_ms", 0)
        })

    questions = sum(row["questions"] for row in rows)
    cache_hits = sum(row["cache_hits"] for row in rows)

    return {
        "days": days,
        "teams": rows,
        "total": {
            "questions": questions,
            "cache_hits": cache_hits,
            "cache_hit_rate": round(cache_hits / questions, 3) if questions else 0.0,
            "tokens": sum(row["tokens"] for row in rows),
            "credits": sum(row["credits"] for row in rows)
        }
    }


def call_cache_service(method: str, path: str):

    try:

        response = httpx.request(
            method,
            f"{CACHE_SERVICE_URL}{path}",
            timeout=10.0
        )

    except httpx.HTTPError:

        raise HTTPException(
            status_code=502,
            detail="Cache service is unavailable"
        )

    if response.status_code == 404:

        raise HTTPException(
            status_code=404,
            detail="Unknown answer"
        )

    if response.is_error:

        raise HTTPException(
            status_code=502,
            detail="Cache service error"
        )

    return response.json()


@app.get("/admin/pending")
def pending_answers(x_api_key: str = Header(...)):

    require_admin(x_api_key)

    return call_cache_service("GET", "/cache/pending")


@app.post("/admin/answers/{entry_id}/approve")
def approve_answer(entry_id: int, x_api_key: str = Header(...)):

    require_admin(x_api_key)

    return call_cache_service("POST", f"/cache/{entry_id}/approve")


@app.delete("/admin/answers/{entry_id}")
def reject_answer(entry_id: int, x_api_key: str = Header(...)):

    require_admin(x_api_key)

    return call_cache_service("DELETE", f"/cache/{entry_id}")


@app.post("/answer")
def get_answer(
    request: AnswerRequest,
    x_api_key: str = Header(...)
):

    start_time = time.perf_counter()

    team = authenticate_team(x_api_key)

    team_id = team["id"]

    try:

        cache_data = cache_stub.Lookup(
            cache_pb2.LookupRequest(question=request.question),
            timeout=60
        )

    except grpc.RpcError:

        raise HTTPException(
            status_code=502,
            detail="Cache service is unavailable"
        )

    if cache_data.cache_hit:

        latency_ms = int(
            (time.perf_counter() - start_time) * 1000
        )

        record_usage(
            team_id=team_id,
            cache_entry_id=cache_data.cache_entry_id,
            cache_hit=True,
            prompt_tokens=0,
            completion_tokens=0,
            latency_ms=latency_ms
        )

        publish_event(team_id, True, 0, 0, 0, latency_ms)

        return {
            "answer": cache_data.answer,
            "cache_hit": True,
            "similarity": cache_data.similarity,
            "credits_charged": 0
        }

    # Cache miss: we reserve the worst-case cost before calling the model and
    # charge the real token count once we have the answer

    estimated_prompt_tokens = estimate_prompt_tokens(
        request.question
    )

    maximum_cost = (
        estimated_prompt_tokens + MAX_COMPLETION_TOKENS
    )

    reserved = reserve_credits(
        team_id,
        maximum_cost
    )

    if not reserved:

        raise HTTPException(
            status_code=402,
            detail={
                "message": "Insufficient credits",
                "estimated_prompt_tokens": estimated_prompt_tokens,
                "maximum_completion_tokens": MAX_COMPLETION_TOKENS,
                "required_credits": maximum_cost
            }
        )

    try:

        inference_response = httpx.post(
            f"{INFERENCE_SERVICE_URL}/generate",
            json={
                "question": request.question,
                "max_tokens": MAX_COMPLETION_TOKENS
            },
            timeout=180.0
        )

        inference_response.raise_for_status()

        generated_data = inference_response.json()

        answer = generated_data["answer"]

        prompt_tokens = generated_data["prompt_tokens"]
        completion_tokens = generated_data["completion_tokens"]

        cache_entry_id = None

        try:

            store_reply = cache_stub.Store(
                cache_pb2.StoreRequest(
                    question=request.question,
                    answer=answer
                ),
                timeout=60
            )

            cache_entry_id = store_reply.id

        except grpc.RpcError:

            # if caching fails the user still gets the answer
            pass

        latency_ms = int(
            (time.perf_counter() - start_time) * 1000
        )

        credits_charged = record_usage(
            team_id=team_id,
            cache_entry_id=cache_entry_id,
            cache_hit=False,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency_ms,
            reserved_amount=maximum_cost
        )

        publish_event(
            team_id,
            False,
            prompt_tokens,
            completion_tokens,
            credits_charged,
            latency_ms
        )

        return {
            "answer": answer,
            "cache_hit": False,
            "cache_entry_id": cache_entry_id,
            "pending_validation": cache_entry_id is not None,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "credits_charged": credits_charged,
            "credits_reserved": maximum_cost,
            "credits_released": maximum_cost - credits_charged,
            "latency_ms": latency_ms
        }

    except httpx.HTTPError:

        release_credits(
            team_id,
            maximum_cost
        )

        raise HTTPException(
            status_code=502,
            detail="Inference service failed"
        )

    except Exception:

        release_credits(
            team_id,
            maximum_cost
        )

        raise HTTPException(
            status_code=500,
            detail="Failed to process the request"
        )