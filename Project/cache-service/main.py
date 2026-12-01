import os
from contextlib import asynccontextmanager

import httpx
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

INFERENCE_SERVICE_URL = os.getenv(
    "INFERENCE_SERVICE_URL",
    "http://inference-service/generate"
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

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=str(e)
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
# Store cache entry endpoint
# --------------------------------------------------

@app.post("/cache")
def store_cache(request: CacheEntryRequest):

    embedding = generate_embedding(request.question)

    try:

        entry_id = save_cache_entry(
            request.question,
            request.answer,
            embedding
        )

        return {
            "message": "Cache entry stored successfully",
            "id": entry_id
        }

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=str(e)
        )


# --------------------------------------------------
# Main semantic cache endpoint
# --------------------------------------------------

@app.post("/answer")
def get_answer(request: QuestionRequest):

    # 1. Generate the question embedding

    embedding = generate_embedding(request.question)

    try:

        # 2. Search for a similar question in PostgreSQL

        cached_entry = search_cache(embedding)

        # 3. Return cached answer if similarity is high enough

        if (
            cached_entry is not None
            and cached_entry["similarity"] >= SIMILARITY_THRESHOLD
        ):

            return {
                "answer": cached_entry["answer"],
                "cache_hit": True,
                "similarity": cached_entry["similarity"],
                "cache_entry_id": cached_entry["id"]
            }

        # 4. Cache miss: call inference-service

        response = httpx.post(
            INFERENCE_SERVICE_URL,
            json={
                "question": request.question
            },
            timeout=180.0
        )

        response.raise_for_status()

        generated_data = response.json()

        answer = generated_data.get("answer")

        if not answer:
            raise HTTPException(
                status_code=502,
                detail="Inference service did not return an answer"
            )

        # 5. Store the new question and answer in PostgreSQL

        entry_id = save_cache_entry(
            request.question,
            answer,
            embedding
        )

        # 6. Return the generated answer

        return {
            "answer": answer,
            "cache_hit": False,
            "similarity": (
                cached_entry["similarity"]
                if cached_entry is not None
                else None
            ),
            "cache_entry_id": entry_id,
            "inference": generated_data
        }

    except httpx.HTTPError as e:

        raise HTTPException(
            status_code=502,
            detail=f"Inference service error: {str(e)}"
        )

    except HTTPException:

        raise

    except Exception as e:

        raise HTTPException(
            status_code=500,
            detail=str(e)
        )