import logging
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

import grpc
import numpy as np
import psycopg

import cache_pb2
import cache_pb2_grpc

from fastapi import FastAPI, HTTPException
from fastembed import TextEmbedding
from pydantic import BaseModel


# Multilingual model, so a question in French can match the same question in English
EMBEDDING_MODEL = os.getenv(
    "EMBEDDING_MODEL",
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
)

# The Dockerfile downloads the model into this folder
MODEL_DIR = os.getenv("MODEL_DIR", "/models")

# Picked on 16 question pairs (see README): at 0.80, 6 of 8 paraphrases hit the
# cache (French included) and none of the 8 different questions did
SIMILARITY_THRESHOLD = float(
    os.getenv("CACHE_SIMILARITY_THRESHOLD", "0.80")
)

GRPC_PORT = os.getenv("GRPC_PORT", "50051")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("cache-service")

model = None


def get_db_connection():
    return psycopg.connect(
        host=os.getenv("DB_HOST", "postgres"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        connect_timeout=5
    )


def add_validation_column():

    # The init SQL only runs on an empty database, so older databases get the column here
    try:

        with get_db_connection() as conn:

            conn.execute(
                """
                ALTER TABLE cache_entries
                ADD COLUMN IF NOT EXISTS validated BOOLEAN NOT NULL DEFAULT FALSE
                """
            )

    except psycopg.Error as error:
        log.warning("Could not check the cache_entries table: %s", error)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global model

    model = TextEmbedding(EMBEDDING_MODEL, cache_dir=MODEL_DIR)
    log.info("Embedding model loaded: %s", EMBEDDING_MODEL)

    add_validation_column()

    grpc_server = create_grpc_server()
    grpc_server.add_insecure_port(f"0.0.0.0:{GRPC_PORT}")
    grpc_server.start()
    log.info("gRPC server started on port %s", GRPC_PORT)

    yield

    grpc_server.stop(5)


app = FastAPI(
    title="TokenWise Cache Service",
    description="Semantic cache using sentence embeddings and PostgreSQL",
    lifespan=lifespan
)


class QuestionRequest(BaseModel):
    question: str


class CacheEntryRequest(BaseModel):
    question: str
    answer: str


def generate_embedding(question: str):

    embedding = next(model.embed([question]))

    return (embedding / np.linalg.norm(embedding)).tolist()


def to_vector(embedding: list):
    return "[" + ",".join(map(str, embedding)) + "]"


def is_cache_hit(entry, threshold: float = SIMILARITY_THRESHOLD):
    return entry is not None and entry["similarity"] >= threshold


def search_cache(embedding: list, validated_only: bool = True):

    vector = to_vector(embedding)

    with get_db_connection() as conn:

        with conn.cursor() as cur:

            cur.execute(
                """
                SELECT
                    id,
                    question,
                    answer,
                    1 - (embedding <=> %s::vector) AS similarity
                FROM cache_entries
                WHERE validated OR NOT %s
                ORDER BY embedding <=> %s::vector
                LIMIT 1
                """,
                (vector, validated_only, vector)
            )

            result = cur.fetchone()

    if result is None:
        return None

    return {
        "id": result[0],
        "question": result[1],
        "answer": result[2],
        "similarity": float(result[3])
    }


def save_cache_entry(question: str, answer: str, embedding: list):

    with get_db_connection() as conn:

        with conn.cursor() as cur:

            cur.execute(
                """
                INSERT INTO cache_entries
                    (question, answer, embedding)
                VALUES
                    (%s, %s, %s::vector)
                RETURNING id
                """,
                (question, answer, to_vector(embedding))
            )

            entry_id = cur.fetchone()[0]

    return entry_id


@app.get("/health")
def health():

    return {
        "status": "ok"
    }


@app.get("/db-health")
def db_health():

    try:

        with get_db_connection() as conn:

            with conn.cursor() as cur:

                cur.execute("SELECT 1")

                result = cur.fetchone()

        return {
            "database": "connected",
            "result": result[0]
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Database connection failed"
        )


@app.post("/embed")
def embed(request: QuestionRequest):

    embedding = generate_embedding(request.question)

    return {
        "question": request.question,
        "embedding": embedding,
        "dimensions": len(embedding)
    }


@app.post("/cache/lookup")
def lookup_cache(request: QuestionRequest):

    try:

        embedding = generate_embedding(request.question)

        # validated answers only
        cached_entry = search_cache(embedding)

        if is_cache_hit(cached_entry):

            return {
                "cache_hit": True,
                "answer": cached_entry["answer"],
                "cache_entry_id": cached_entry["id"],
                "similarity": cached_entry["similarity"]
            }

        return {
            "cache_hit": False,
            "answer": None,
            "cache_entry_id": None,
            "similarity": (
                cached_entry["similarity"]
                if cached_entry is not None
                else None
            )
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Cache lookup failed"
        )


@app.post("/cache")
def store_cache(request: CacheEntryRequest):

    # New answers stay pending until an admin approves them. If the same question
    # comes back before that, we keep the pending one instead of adding a copy.

    try:

        embedding = generate_embedding(request.question)

        existing = search_cache(embedding, validated_only=False)

        if is_cache_hit(existing):

            return {
                "message": "A similar answer is already waiting for validation",
                "id": existing["id"]
            }

        entry_id = save_cache_entry(
            request.question,
            request.answer,
            embedding
        )

        return {
            "message": "Cache entry stored, waiting for validation",
            "id": entry_id
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Failed to store cache entry"
        )


class CacheGrpc(cache_pb2_grpc.CacheServicer):

    # Same work as the REST endpoints above, called by the gateway

    def Lookup(self, request, context):

        try:

            result = lookup_cache(
                QuestionRequest(question=request.question)
            )

        except HTTPException as error:
            context.abort(grpc.StatusCode.INTERNAL, error.detail)

        return cache_pb2.LookupReply(**result)

    def Store(self, request, context):

        try:

            result = store_cache(
                CacheEntryRequest(
                    question=request.question,
                    answer=request.answer
                )
            )

        except HTTPException as error:
            context.abort(grpc.StatusCode.INTERNAL, error.detail)

        return cache_pb2.StoreReply(id=result["id"])


def create_grpc_server():

    server = grpc.server(ThreadPoolExecutor(max_workers=10))

    cache_pb2_grpc.add_CacheServicer_to_server(CacheGrpc(), server)

    return server


@app.get("/cache/pending")
def pending_entries():

    with get_db_connection() as conn:

        rows = conn.execute(
            """
            SELECT id, question, answer, created_at
            FROM cache_entries
            WHERE NOT validated
            ORDER BY created_at
            """
        ).fetchall()

    return [
        {
            "id": entry_id,
            "question": question,
            "answer": answer,
            "created_at": created_at.isoformat() if created_at else None
        }
        for entry_id, question, answer, created_at in rows
    ]


@app.post("/cache/{entry_id}/approve")
def approve_entry(entry_id: int):

    with get_db_connection() as conn:

        updated = conn.execute(
            "UPDATE cache_entries SET validated = TRUE WHERE id = %s RETURNING id",
            (entry_id,)
        ).fetchone()

    if updated is None:
        raise HTTPException(status_code=404, detail="Unknown cache entry")

    return {"id": entry_id, "validated": True}


@app.delete("/cache/{entry_id}")
def reject_entry(entry_id: int):

    with get_db_connection() as conn:

        deleted = conn.execute(
            "DELETE FROM cache_entries WHERE id = %s RETURNING id",
            (entry_id,)
        ).fetchone()

    if deleted is None:
        raise HTTPException(status_code=404, detail="Unknown cache entry")

    return {"id": entry_id, "deleted": True}
