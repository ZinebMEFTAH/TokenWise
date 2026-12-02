import os
from contextlib import asynccontextmanager

import psycopg

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer


# --------------------------------------------------
# Configuration
# --------------------------------------------------

EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

SIMILARITY_THRESHOLD = float(
    os.getenv("CACHE_SIMILARITY_THRESHOLD", "0.90")
)

model = None


# --------------------------------------------------
# Application startup
# --------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    global model

    print("Loading embedding model...")

    model = SentenceTransformer(EMBEDDING_MODEL)

    print("Embedding model loaded!")

    yield

    print("Cache service shutting down...")


app = FastAPI(
    title="TokenWise Cache Service",
    description="Semantic cache using sentence embeddings and PostgreSQL",
    lifespan=lifespan
)


# --------------------------------------------------
# Request models
# --------------------------------------------------

class QuestionRequest(BaseModel):
    question: str


class CacheEntryRequest(BaseModel):
    question: str
    answer: str


# --------------------------------------------------
# PostgreSQL connection
# --------------------------------------------------

def get_db_connection():
    return psycopg.connect(
        host=os.getenv("DB_HOST", "postgres"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD")
    )


# --------------------------------------------------
# Embedding generation
# --------------------------------------------------

def generate_embedding(question: str):

    embedding = model.encode(
        question,
        normalize_embeddings=True
    )

    return embedding.tolist()


# --------------------------------------------------
# Store an entry in PostgreSQL
# --------------------------------------------------

def save_cache_entry(question: str, answer: str, embedding: list):

    embedding_str = "[" + ",".join(
        map(str, embedding)
    ) + "]"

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
                (question, answer, embedding_str)
            )

            entry_id = cur.fetchone()[0]

    return entry_id


# --------------------------------------------------
# Search PostgreSQL for the closest question
# --------------------------------------------------

def search_cache(embedding: list):

    embedding_str = "[" + ",".join(
        map(str, embedding)
    ) + "]"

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
                ORDER BY embedding <=> %s::vector
                LIMIT 1
                """,
                (embedding_str, embedding_str)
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


# --------------------------------------------------
# Health endpoints
# --------------------------------------------------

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


# --------------------------------------------------
# Generate embedding endpoint
# --------------------------------------------------

@app.post("/embed")
def embed(request: QuestionRequest):

    embedding = generate_embedding(request.question)

    return {
        "question": request.question,
        "embedding": embedding,
        "dimensions": len(embedding)
    }


# --------------------------------------------------
# Cache lookup endpoint
# --------------------------------------------------

@app.post("/cache/lookup")
def lookup_cache(request: QuestionRequest):

    try:

        # Generate an embedding for the incoming question
        embedding = generate_embedding(request.question)

        # Search for the closest cached question
        cached_entry = search_cache(embedding)

        # Return the cached answer if similarity is high enough
        if (
            cached_entry is not None
            and cached_entry["similarity"] >= SIMILARITY_THRESHOLD
        ):

            return {
                "cache_hit": True,
                "answer": cached_entry["answer"],
                "cache_entry_id": cached_entry["id"],
                "similarity": cached_entry["similarity"]
            }

        # No sufficiently similar answer was found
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


# --------------------------------------------------
# Store a generated answer in the cache
# --------------------------------------------------

@app.post("/cache")
def store_cache(request: CacheEntryRequest):

    try:

        embedding = generate_embedding(request.question)

        entry_id = save_cache_entry(
            request.question,
            request.answer,
            embedding
        )

        return {
            "message": "Cache entry stored successfully",
            "id": entry_id
        }

    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Failed to store cache entry"
        )