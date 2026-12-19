"""Puts the FAQ answers in the cache, already validated.

Runs inside the cache-service pod (see k8s/warm-cache.sh) and reads the FAQ on stdin.
"""
import json
import sys
import urllib.request

URL = "http://localhost:8001"


def call(method, path, body=None):
    data = json.dumps(body).encode() if body else None
    request = urllib.request.Request(
        URL + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


faq = json.load(sys.stdin)
pending = [entry["id"] for entry in call("GET", "/cache/pending")]
added = 0

for entry in faq:

    if call("POST", "/cache/lookup", {"question": entry["question"]})["cache_hit"]:
        print("already in the cache:", entry["question"])
        continue

    entry_id = call("POST", "/cache", entry)["id"]

    # A generated answer to a similar question is waiting: the admin has to look at it
    if entry_id in pending:
        print("similar answer waiting for validation:", entry["question"])
        continue

    call("POST", f"/cache/{entry_id}/approve")
    added += 1

print(f"{added} of {len(faq)} answers added")
