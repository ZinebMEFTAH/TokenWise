"""Tests for the cache-service, with the embedding model and the database replaced by fakes."""
import pytest
from fastapi.testclient import TestClient

import main

# No "with": the lifespan (model download, database check) does not run
client = TestClient(main.app)


@pytest.fixture(autouse=True)
def fake_embedding(monkeypatch):
    monkeypatch.setattr(main, "generate_embedding", lambda question: [0.1] * 384)


def entry(similarity, entry_id=7):
    return {"id": entry_id, "question": "How do I reset my password?", "answer": "Click on 'Forgot password'.", "similarity": similarity}


def test_threshold():
    assert main.is_cache_hit(entry(0.80), threshold=0.80)
    assert not main.is_cache_hit(entry(0.79), threshold=0.80)
    assert not main.is_cache_hit(None, threshold=0.80)


def test_vector_format_for_pgvector():
    assert main.to_vector([0.5, -1.0]) == "[0.5,-1.0]"


def test_lookup_hit_returns_the_stored_answer(monkeypatch):
    monkeypatch.setattr(main, "search_cache", lambda embedding, validated_only=True: entry(0.93))
    body = client.post("/cache/lookup", json={"question": "I forgot my password"}).json()
    assert body["cache_hit"] is True
    assert body["answer"] == "Click on 'Forgot password'."
    assert body["cache_entry_id"] == 7


def test_lookup_miss_below_threshold(monkeypatch):
    monkeypatch.setattr(main, "search_cache", lambda embedding, validated_only=True: entry(0.40))
    body = client.post("/cache/lookup", json={"question": "Do you deliver on Sundays?"}).json()
    assert body["cache_hit"] is False
    assert body["answer"] is None
    assert body["similarity"] == 0.40


def test_lookup_only_searches_validated_answers(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "search_cache", lambda embedding, validated_only=True: calls.append(validated_only))
    client.post("/cache/lookup", json={"question": "hi"})
    assert calls == [True]


def test_store_does_not_duplicate_a_pending_answer(monkeypatch):
    saved = []
    monkeypatch.setattr(main, "search_cache", lambda embedding, validated_only=True: entry(0.97, entry_id=12))
    monkeypatch.setattr(main, "save_cache_entry", lambda *args: saved.append(args) or 99)
    body = client.post("/cache", json={"question": "Reset my password?", "answer": "..."}).json()
    assert body["id"] == 12
    assert saved == []


def test_store_new_answer(monkeypatch):
    monkeypatch.setattr(main, "search_cache", lambda embedding, validated_only=True: None)
    monkeypatch.setattr(main, "save_cache_entry", lambda *args: 99)
    body = client.post("/cache", json={"question": "Do you ship to Belgium?", "answer": "Yes."}).json()
    assert body["id"] == 99
