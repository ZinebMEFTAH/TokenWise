"""Tests for the inference-service, with a fake model backend (no real LLM needed)."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture
def client():
    """Returns a function that starts the app with a fake backend.

    `handler` receives each request the app sends to the backend and returns
    the response the backend would give.
    """
    def start(handler):
        main.app.state.client = httpx.AsyncClient(
            base_url=main.LLM_BASE_URL, transport=httpx.MockTransport(handler)
        )
        return test_client

    with TestClient(main.app) as test_client:
        yield start


def chat_completion(answer="Click on 'Forgot password'.", prompt_tokens=30, completion_tokens=8):
    return {
        "choices": [{"message": {"role": "assistant", "content": answer}}],
        "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
    }


def test_health(client):
    response = client(lambda request: httpx.Response(500)).get("/health")
    assert response.status_code == 200


def test_generate_returns_the_backend_answer(client):
    sent = {}

    def backend(request):
        sent["path"] = request.url.path
        sent["body"] = json.loads(request.content)
        return httpx.Response(200, json=chat_completion())

    response = client(backend).post("/generate", json={"question": "How do I reset my password?"})

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "Click on 'Forgot password'."
    assert body["prompt_tokens"] == 30
    assert body["completion_tokens"] == 8
    # the question is sent to the backend in the OpenAI chat format
    assert sent["path"].endswith("/chat/completions")
    assert sent["body"]["model"] == main.LLM_MODEL
    assert sent["body"]["messages"][-1] == {"role": "user", "content": "How do I reset my password?"}


def test_empty_question_is_rejected(client):
    response = client(lambda request: httpx.Response(200, json=chat_completion())).post(
        "/generate", json={"question": ""}
    )
    assert response.status_code == 422


def test_backend_error_gives_502(client):
    response = client(lambda request: httpx.Response(500)).post("/generate", json={"question": "hi"})
    assert response.status_code == 502


def test_backend_timeout_gives_504(client):
    def backend(request):
        raise httpx.ReadTimeout("too slow", request=request)

    response = client(backend).post("/generate", json={"question": "hi"})
    assert response.status_code == 504


def test_ready_when_backend_answers(client):
    response = client(lambda request: httpx.Response(200, json={"data": []})).get("/ready")
    assert response.status_code == 200


def test_not_ready_when_backend_is_down(client):
    def backend(request):
        raise httpx.ConnectError("connection refused", request=request)

    response = client(backend).get("/ready")
    assert response.status_code == 503
