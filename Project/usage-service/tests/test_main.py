"""Tests for the usage-service logic that needs neither Redis nor PostgreSQL."""
import json
from datetime import date

import pytest

from main import InvalidEvent, parse_event, summarize, summarize_teams


def event(**changes):
    base = {
        "type": "question.answered",
        "team_id": 3,
        "cache_hit": False,
        "prompt_tokens": 32,
        "completion_tokens": 80,
        "credits": 112,
        "latency_ms": 3978,
        "at": "2026-12-14T10:12:03Z",
    }
    base.update(changes)
    return json.dumps(base)


def test_valid_event_is_parsed():
    parsed = parse_event(event())
    assert parsed["team_id"] == 3
    assert parsed["day"] == date(2026, 12, 14)
    assert parsed["cache_hit"] == 0
    assert parsed["credits"] == 112


def test_cache_hit_counts_as_one():
    assert parse_event(event(cache_hit=True))["cache_hit"] == 1


@pytest.mark.parametrize(
    "raw",
    [
        "not json at all",
        json.dumps(["a", "list"]),
        event(type="order.created"),
        event(team_id="3"),          # number sent as text
        event(credits=True),         # boolean where a number is expected
        event(prompt_tokens=-5),     # negative
        event(cache_hit="yes"),
        event(at="yesterday"),
    ],
)
def test_invalid_events_are_refused(raw):
    with pytest.raises(InvalidEvent):
        parse_event(raw)


def test_missing_field_is_refused():
    data = json.loads(event())
    del data["latency_ms"]
    with pytest.raises(InvalidEvent):
        parse_event(json.dumps(data))


def test_summarize_adds_up_the_days():
    rows = [
        # day, questions, cache_hits, prompt_tokens, completion_tokens, credits, total_latency_ms
        (date(2026, 12, 13), 4, 1, 100, 200, 300, 8000),
        (date(2026, 12, 14), 6, 5, 30, 50, 80, 1200),
    ]
    result = summarize(3, rows)
    assert result["days"][0]["avg_latency_ms"] == 2000
    assert result["total"]["questions"] == 10
    assert result["total"]["cache_hits"] == 6
    assert result["total"]["cache_hit_rate"] == 0.6
    assert result["total"]["tokens"] == 380
    assert result["total"]["credits"] == 380


def test_summarize_without_usage():
    result = summarize(7, [])
    assert result["days"] == []
    assert result["total"]["cache_hit_rate"] == 0.0


def test_summarize_teams():
    rows = [
        # team_id, questions, cache_hits, tokens, credits, total_latency_ms
        (3, 10, 6, 380, 380, 9200),
        (5, 0, 0, 0, 0, 0),
    ]
    teams = summarize_teams(rows)
    assert teams[0] == {
        "team_id": 3, "questions": 10, "cache_hits": 6, "cache_hit_rate": 0.6,
        "tokens": 380, "credits": 380, "avg_latency_ms": 920,
    }
    assert teams[1]["cache_hit_rate"] == 0.0
