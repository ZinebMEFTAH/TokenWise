"""Tests for the gateway, with the database, Redis and the other services replaced by fakes."""
import grpc
import pytest
import redis
from fastapi.testclient import TestClient

import cache_pb2
import main

client = TestClient(main.app)

ADMIN = "tw_admin_test"
TEAM = {"id": 3, "name": "alpha-support", "daily_token_quota": 50000}


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    monkeypatch.setattr(main, "ADMIN_API_KEY", ADMIN)

    def authenticate(api_key):
        if api_key != "tw_team":
            raise main.HTTPException(status_code=401, detail="Invalid API key")
        return TEAM

    monkeypatch.setattr(main, "authenticate_team", authenticate)


def test_admin_key_check():
    assert main.is_admin(ADMIN)
    assert not main.is_admin("tw_team")


def test_no_admin_key_configured_means_no_admin(monkeypatch):
    monkeypatch.setattr(main, "ADMIN_API_KEY", "")
    assert not main.is_admin("")


def test_me():
    assert client.get("/me", headers={"X-API-Key": ADMIN}).json() == {"role": "admin"}
    team = client.get("/me", headers={"X-API-Key": "tw_team"}).json()
    assert team["role"] == "team" and team["team"]["name"] == "alpha-support"
    assert client.get("/me", headers={"X-API-Key": "tw_wrong"}).status_code == 401


@pytest.mark.parametrize("method, path", [
    ("GET", "/admin/usage"),
    ("GET", "/admin/pending"),
    ("POST", "/admin/answers/1/approve"),
    ("DELETE", "/admin/answers/1"),
])
def test_admin_endpoints_refuse_a_team_key(method, path):
    assert client.request(method, path, headers={"X-API-Key": "tw_team"}).status_code == 403


def test_admin_can_list_pending_answers(monkeypatch):
    monkeypatch.setattr(main, "call_cache_service", lambda method, path: [{"id": 1, "question": "q", "answer": "a"}])
    response = client.get("/admin/pending", headers={"X-API-Key": ADMIN})
    assert response.status_code == 200
    assert response.json()[0]["id"] == 1


def test_publishing_an_event_never_raises(monkeypatch):
    def broken(*args):
        raise redis.ConnectionError("Redis is down")
    monkeypatch.setattr(main.events, "lpush", broken)
    main.publish_event(3, True, 0, 0, 0, 40)


def test_cache_hit_is_free_and_published(monkeypatch):
    published = []
    monkeypatch.setattr(main.cache_stub, "Lookup", lambda request, timeout: cache_pb2.LookupReply(
        cache_hit=True, answer="Click on 'Forgot password'.", cache_entry_id=7, similarity=0.91))
    monkeypatch.setattr(main, "record_usage", lambda **kw: 0)
    monkeypatch.setattr(main, "publish_event", lambda *args: published.append(args))

    body = client.post("/answer", headers={"X-API-Key": "tw_team"}, json={"question": "I forgot my password"}).json()

    assert body["cache_hit"] is True
    assert body["credits_charged"] == 0
    assert published[0][:2] == (3, True)


def test_cache_miss_without_credits_never_calls_the_model(monkeypatch):
    called = []
    monkeypatch.setattr(main.cache_stub, "Lookup", lambda request, timeout: cache_pb2.LookupReply(cache_hit=False, similarity=0.2))
    monkeypatch.setattr(main.httpx, "post", lambda url, **kw: called.append(url))
    monkeypatch.setattr(main, "reserve_credits", lambda team_id, amount: False)

    response = client.post("/answer", headers={"X-API-Key": "tw_team"}, json={"question": "Do you ship to Belgium?"})

    assert response.status_code == 402
    assert called == []


def test_cache_service_down_returns_502(monkeypatch):
    def broken(request, timeout):
        raise grpc.RpcError()
    monkeypatch.setattr(main.cache_stub, "Lookup", broken)

    response = client.post("/answer", headers={"X-API-Key": "tw_team"}, json={"question": "hi"})

    assert response.status_code == 502


def test_database_down_returns_503(monkeypatch):
    def broken(**kw):
        raise main.psycopg.OperationalError("database is down")
    monkeypatch.setattr(main.psycopg, "connect", broken)

    response = client.get("/admin/usage", headers={"X-API-Key": ADMIN})

    assert response.status_code == 503
