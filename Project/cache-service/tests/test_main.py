"""Tests for the cache-service, with the embedding model and the database replaced by fakes."""
import grpc
import pytest
from fastapi.testclient import TestClient

import cache_pb2
import cache_pb2_grpc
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


@pytest.fixture
def stub():
    # real gRPC server on a free port
    server = main.create_grpc_server()
    port = server.add_insecure_port("localhost:0")
    server.start()
    with grpc.insecure_channel(f"localhost:{port}") as channel:
        yield cache_pb2_grpc.CacheStub(channel)
    server.stop(0)


def test_grpc_lookup_hit(stub, monkeypatch):
    monkeypatch.setattr(main, "search_cache", lambda embedding, validated_only=True: entry(0.93))
    reply = stub.Lookup(cache_pb2.LookupRequest(question="I forgot my password"), timeout=5)
    assert reply.cache_hit
    assert reply.answer == "Click on 'Forgot password'."
    assert reply.cache_entry_id == 7


def test_grpc_lookup_miss_on_empty_cache(stub, monkeypatch):
    monkeypatch.setattr(main, "search_cache", lambda embedding, validated_only=True: None)
    reply = stub.Lookup(cache_pb2.LookupRequest(question="hi"), timeout=5)
    assert not reply.cache_hit


def test_grpc_store(stub, monkeypatch):
    monkeypatch.setattr(main, "search_cache", lambda embedding, validated_only=True: None)
    monkeypatch.setattr(main, "save_cache_entry", lambda *args: 99)
    reply = stub.Store(cache_pb2.StoreRequest(question="Do you ship to Belgium?", answer="Yes."), timeout=5)
    assert reply.id == 99


def test_grpc_error_when_the_database_is_down(stub, monkeypatch):
    def broken(embedding, validated_only=True):
        raise main.psycopg.OperationalError("database is down")
    monkeypatch.setattr(main, "search_cache", broken)
    with pytest.raises(grpc.RpcError) as error:
        stub.Lookup(cache_pb2.LookupRequest(question="hi"), timeout=5)
    assert error.value.code() == grpc.StatusCode.INTERNAL
